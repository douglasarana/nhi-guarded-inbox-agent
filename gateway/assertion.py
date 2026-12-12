import base64
import hashlib
import json
import time
import uuid
from typing import Protocol

from azure.core.credentials import TokenCredential
from azure.keyvault.keys.crypto import CryptographyClient, SignatureAlgorithm

from gateway.config import Settings

ASSERTION_LIFETIME_SECONDS = 600


class Signer(Protocol):
    def sign(self, data: bytes) -> bytes: ...


class KeyVaultSigner:
    def __init__(self, key_id: str, credential: TokenCredential):
        self._client = CryptographyClient(key_id, credential)

    def sign(self, data: bytes) -> bytes:
        digest = hashlib.sha256(data).digest()
        return self._client.sign(SignatureAlgorithm.rs256, digest).signature


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def x5t_from_thumbprint(thumbprint: str) -> str:
    raw = bytes.fromhex(thumbprint.replace(":", "").strip())
    if len(raw) != 20:
        raise ValueError("CERT_THUMBPRINT must be a SHA-1 thumbprint (40 hex characters)")
    return b64url(raw)


def token_endpoint(tenant_id: str) -> str:
    return f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"


def _encode_json(value: dict) -> str:
    return b64url(json.dumps(value, separators=(",", ":")).encode("utf-8"))


def build_client_assertion(settings: Settings, signer: Signer, now: float | None = None) -> str:
    issued_at = int(time.time() if now is None else now)
    header = {"alg": "RS256", "typ": "JWT", "x5t": x5t_from_thumbprint(settings.cert_thumbprint)}
    claims = {
        "aud": token_endpoint(settings.tenant_id),
        "iss": settings.client_id,
        "sub": settings.client_id,
        "jti": str(uuid.uuid4()),
        "nbf": issued_at,
        "iat": issued_at,
        "exp": issued_at + ASSERTION_LIFETIME_SECONDS,
    }
    signing_input = f"{_encode_json(header)}.{_encode_json(claims)}"
    signature = signer.sign(signing_input.encode("ascii"))
    return f"{signing_input}.{b64url(signature)}"
