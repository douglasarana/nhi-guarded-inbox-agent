import sys
import time

import httpx
from azure.identity import ManagedIdentityCredential

from gateway.config import load_service_settings, load_settings
from gateway.server import PROCESS_PATH
from gateway.signature import sign
from gateway.vault import load_secrets

TIMEOUT_SECONDS = 180
BUSY = 409


def main() -> int:
    settings = load_settings()
    service = load_service_settings()
    with ManagedIdentityCredential() as credential:
        secret = load_secrets(settings.key_vault_url, credential, {"hmac": service.secrets["hmac"]})["hmac"]
    body = b"{}"
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Gateway-Timestamp": timestamp,
        "X-Gateway-Signature": sign(secret, timestamp, "POST", PROCESS_PATH, body),
    }
    url = f"http://{service.server['host']}:{service.server['port']}{PROCESS_PATH}"
    response = httpx.post(url, content=body, headers=headers, timeout=TIMEOUT_SECONDS)
    print(response.status_code, response.text)
    return 0 if response.is_success or response.status_code == BUSY else 1


if __name__ == "__main__":
    sys.exit(main())
