import threading
import time
from http.server import HTTPServer

import httpx
import pytest

from gateway.server import PROCESS_PATH, Busy, make_handler
from gateway.signature import Verifier, sign

SECRET = "test-secret"


@pytest.fixture
def gateway():
    state = {"audits": [], "runs": 0, "fail": False, "busy": False}

    def run_pipeline():
        if state["busy"]:
            raise Busy
        state["runs"] += 1
        if state["fail"]:
            raise RuntimeError("boom")
        return {"done": 1}

    def audit(event, outcome, message_id=None, details=None):
        state["audits"].append((event, outcome, details["reason"]))

    server = HTTPServer(("127.0.0.1", 0), make_handler(Verifier(SECRET), run_pipeline, audit))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}") as client:
        yield client, state
    server.shutdown()
    server.server_close()


def signed(body=b"{}"):
    timestamp = str(int(time.time()))
    return {
        "X-Gateway-Timestamp": timestamp,
        "X-Gateway-Signature": sign(SECRET, timestamp, "POST", PROCESS_PATH, body),
    }


def test_signed_request_runs_pipeline(gateway):
    client, state = gateway
    response = client.post(PROCESS_PATH, content=b"{}", headers=signed())
    assert response.status_code == 200
    assert response.json() == {"processed": {"done": 1}}
    assert state["runs"] == 1


def test_unsigned_request_is_rejected_and_audited(gateway):
    client, state = gateway
    response = client.post(PROCESS_PATH, content=b"{}")
    assert response.status_code == 401
    assert state["runs"] == 0
    assert state["audits"] == [("request_rejected", "denied", "missing signature")]


def test_replayed_request_is_rejected(gateway):
    client, state = gateway
    headers = signed()
    client.post(PROCESS_PATH, content=b"{}", headers=headers)
    assert client.post(PROCESS_PATH, content=b"{}", headers=headers).status_code == 401
    assert state["runs"] == 1


def test_large_body_rejected_before_signature(gateway):
    client, state = gateway
    assert client.post(PROCESS_PATH, content=b"x" * 5000).status_code == 413
    assert state["audits"] == []


def test_wrong_path_and_method(gateway):
    client, _ = gateway
    assert client.post("/other", content=b"{}", headers=signed()).status_code == 404
    assert client.get(PROCESS_PATH).status_code == 405


def test_pipeline_error_returns_502_without_details(gateway):
    client, state = gateway
    state["fail"] = True
    response = client.post(PROCESS_PATH, content=b"{}", headers=signed())
    assert response.status_code == 502
    assert response.json() == {"error": "pipeline_failed"}


def test_busy_cycle_returns_409_and_is_audited(gateway):
    client, state = gateway
    state["busy"] = True
    response = client.post(PROCESS_PATH, content=b"{}", headers=signed())
    assert response.status_code == 409
    assert state["runs"] == 0
    assert state["audits"] == [("run_skipped", "busy", "cycle already running")]
