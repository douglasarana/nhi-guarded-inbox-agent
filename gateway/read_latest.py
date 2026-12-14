import sys

import httpx
from azure.core.exceptions import AzureError
from azure.identity import ManagedIdentityCredential

from gateway.assertion import KeyVaultSigner
from gateway.auth import GraphTokenProvider, TokenError
from gateway.config import ConfigError, load_settings
from gateway.graph import GraphError, GraphReader


def printable(value: object) -> str:
    return "".join(ch if ch.isprintable() else " " for ch in str(value or ""))


def format_message(message: dict) -> str:
    sender = (message.get("from") or {}).get("emailAddress") or {}
    return "\n".join(
        [
            f"Subject: {printable(message.get('subject'))}",
            f"From: {printable(sender.get('name'))} <{printable(sender.get('address'))}>",
            f"Received: {printable(message.get('receivedDateTime'))}",
        ]
    )


def main() -> int:
    try:
        settings = load_settings()
        with ManagedIdentityCredential() as credential:
            signer = KeyVaultSigner(settings.key_id, credential)
            tokens = GraphTokenProvider(settings, signer)
            with httpx.Client(timeout=30) as client:
                message = GraphReader(tokens, settings.mailbox, client).latest_message()
    except (ConfigError, TokenError, GraphError, OSError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except AzureError as exc:
        print(f"error: {type(exc).__name__}: {exc.message}", file=sys.stderr)
        return 1
    except httpx.HTTPError as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(format_message(message) if message else "No messages.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
