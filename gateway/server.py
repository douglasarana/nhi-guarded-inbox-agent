import json
import logging
import sys
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import psycopg
from azure.identity import ManagedIdentityCredential

from gateway.anthropic_auth import build_client
from gateway.approvals import Approvals, listen
from gateway.anthropic_classifier import AnthropicClassifier
from gateway.assertion import KeyVaultSigner
from gateway.auth import GraphTokenProvider
from gateway.classifier import load_schema
from gateway.config import load_classifier_settings, load_service_settings, load_settings
from gateway.db import Store
from gateway.drafter import AnthropicDrafter, load_draft_schema
from gateway.graph import GraphReader, GraphSender
from gateway.monday import MondayClient
from gateway.pipeline import Pipeline
from gateway.signature import SignatureError, Verifier
from gateway.slack import SlackNotifier
from gateway.vault import load_secrets

PROCESS_PATH = "/v1/process"
MAX_BODY_BYTES = 4096
REQUEST_TIMEOUT_SECONDS = 10
ACTOR = "nhi1-quotes"

log = logging.getLogger("gateway.server")


class Busy(Exception):
    pass


def make_handler(verifier: Verifier, run_pipeline, audit):
    class Handler(BaseHTTPRequestHandler):
        server_version = "dial-gateway"
        sys_version = ""
        timeout = REQUEST_TIMEOUT_SECONDS

        def do_POST(self):
            if self.path != PROCESS_PATH:
                return self._reply(404, {"error": "not_found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._reply(400, {"error": "bad_length"})
            if length < 0 or length > MAX_BODY_BYTES:
                return self._reply(413, {"error": "too_large"})
            body = self.rfile.read(length)
            try:
                verifier.verify(
                    self.headers.get("X-Gateway-Timestamp"),
                    self.headers.get("X-Gateway-Signature"),
                    "POST",
                    self.path,
                    body,
                )
            except SignatureError as exc:
                audit("request_rejected", "denied", None, {"reason": str(exc), "client": self.client_address[0]})
                return self._reply(401, {"error": "unauthorized"})
            try:
                counts = run_pipeline()
            except Busy:
                audit("run_skipped", "busy", None, {"reason": "cycle already running"})
                return self._reply(409, {"error": "busy"})
            except Exception as exc:
                log.error("pipeline failed error=%s", type(exc).__name__)
                return self._reply(502, {"error": "pipeline_failed"})
            return self._reply(200, {"processed": counts})

        def do_GET(self):
            self._reply(405, {"error": "method_not_allowed"})

        do_PUT = do_DELETE = do_PATCH = do_HEAD = do_GET

        def _reply(self, status: int, payload: dict):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def log_message(self, format, *args):
            log.info("%s %s", self.client_address[0], format % args)

    return Handler


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("gateway").setLevel(logging.INFO)
    settings = load_settings()
    service = load_service_settings()
    classifier_settings = load_classifier_settings()
    schema = load_schema()
    credential = ManagedIdentityCredential()
    secrets = load_secrets(settings.key_vault_url, credential, service.secrets)
    http = httpx.Client(timeout=30)
    graph_tokens = GraphTokenProvider(settings, KeyVaultSigner(settings.key_id, credential))
    reader = GraphReader(graph_tokens, settings.mailbox, http)
    anthropic = build_client(classifier_settings)
    classifier = AnthropicClassifier(anthropic, classifier_settings.model, schema)
    drafter = AnthropicDrafter(anthropic, classifier_settings.model, load_draft_schema())
    monday = MondayClient(secrets["monday"], http)
    slack = SlackNotifier(secrets["slack"], service.slack["channel"], http)

    def connect():
        return psycopg.connect(**service.database, password=secrets["database"], autocommit=True)

    def run_pipeline():
        with connect() as conn:
            store = Store(conn, ACTOR)
            if not store.try_lock():
                raise Busy
            return Pipeline(reader, classifier, store, monday, slack, drafter, settings.mailbox).run()

    def audit(event, outcome, message_id=None, details=None):
        with connect() as conn:
            Store(conn, ACTOR).audit(event, outcome, message_id, details)

    @contextmanager
    def open_store():
        with connect() as conn:
            yield Store(conn, ACTOR)

    sender = GraphSender(graph_tokens, settings.mailbox, http)
    approvals = Approvals(open_store, slack, sender, service.slack["approvers"], service.slack["channel"], service.slack["escalate_to"])
    listen(secrets["slack_app"], approvals)

    handler = make_handler(Verifier(secrets["hmac"]), run_pipeline, audit)
    server = HTTPServer((service.server["host"], int(service.server["port"])), handler)
    log.info("listening on %s:%s", service.server["host"], service.server["port"])
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
