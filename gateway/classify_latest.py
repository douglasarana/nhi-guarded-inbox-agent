import logging
import sys

import anthropic
import httpx
from azure.core.exceptions import AzureError
from azure.identity import ManagedIdentityCredential

from gateway.anthropic_auth import build_client
from gateway.anthropic_classifier import AnthropicClassifier
from gateway.assertion import KeyVaultSigner
from gateway.auth import GraphTokenProvider, TokenError
from gateway.classifier import load_schema
from gateway.config import ConfigError, load_classifier_settings, load_settings
from gateway.graph import GraphError, GraphReader
from gateway.read_latest import printable

MAX_ID_LENGTH = 200
MAX_ERROR_LENGTH = 500

log = logging.getLogger("gateway.classify")


def describe_anthropic_error(exc: anthropic.AnthropicError) -> str:
    if isinstance(exc, anthropic.WorkloadIdentityError):
        return f"{type(exc).__name__}: {exc}"
    if isinstance(exc, anthropic.APIStatusError):
        text = f"{type(exc).__name__}: {exc.status_code} request_id={exc.request_id}"
        if 400 <= exc.status_code < 500:
            error = exc.body.get("error") if isinstance(exc.body, dict) else None
            message = error.get("message") if isinstance(error, dict) else None
            if message:
                text += f": {printable(message)[:MAX_ERROR_LENGTH]}"
        return text
    return type(exc).__name__


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    log.setLevel(logging.INFO)
    try:
        settings = load_settings()
        classifier_settings = load_classifier_settings()
        schema = load_schema()
        with ManagedIdentityCredential() as credential:
            signer = KeyVaultSigner(settings.key_id, credential)
            tokens = GraphTokenProvider(settings, signer)
            with httpx.Client(timeout=30) as client:
                message = GraphReader(tokens, settings.mailbox, client).latest_message(include_body=True)
        if not message:
            print("No messages.")
            return 0
        with build_client(classifier_settings) as client:
            result = AnthropicClassifier(client, classifier_settings.model, schema).classify(message)
    except (ConfigError, TokenError, GraphError, OSError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except AzureError as exc:
        print(f"error: {type(exc).__name__}: {exc.message}", file=sys.stderr)
        return 1
    except httpx.HTTPError as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)
        return 1
    except anthropic.AnthropicError as exc:
        print(f"error: {describe_anthropic_error(exc)}", file=sys.stderr)
        return 1
    log.info(
        "classified message_id=%s category=%s confidence=%.2f",
        printable(message.get("internetMessageId"))[:MAX_ID_LENGTH],
        result["category"],
        result["confidence"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
