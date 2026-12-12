import base64
import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from gateway import assertion
from gateway.assertion import KeyVaultSigner, build_client_assertion, x5t_from_thumbprint
from gateway.config import load_settings

REPO_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"


def _b64decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


class LocalRsaSigner:
    def __init__(self):
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def sign(self, data: bytes) -> bytes:
        return self.private_key.sign(data, padding.PKCS1v15(), hashes.SHA256())


@pytest.fixture
def settings():
    return load_settings(REPO_CONFIG, environ={})


def test_x5t_from_thumbprint():
    assert x5t_from_thumbprint("00" * 20) == "A" * 27
    expected = base64.urlsafe_b64encode(bytes.fromhex("F9F03FBD1AE6777F2325ADE1921C0DC850AB22D9")).rstrip(b"=").decode()
    assert x5t_from_thumbprint("f9:f0:3f:bd:1a:e6:77:7f:23:25:ad:e1:92:1c:0d:c8:50:ab:22:d9") == expected


def test_x5t_rejects_wrong_length():
    with pytest.raises(ValueError):
        x5t_from_thumbprint("ABCD")


def test_build_client_assertion(settings):
    signer = LocalRsaSigner()
    token = build_client_assertion(settings, signer, now=1_800_000_000)
    header_b64, claims_b64, signature_b64 = token.split(".")

    signer.private_key.public_key().verify(
        _b64decode(signature_b64),
        f"{header_b64}.{claims_b64}".encode("ascii"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )

    header = json.loads(_b64decode(header_b64))
    assert header == {"alg": "RS256", "typ": "JWT", "x5t": x5t_from_thumbprint(settings.cert_thumbprint)}

    claims = json.loads(_b64decode(claims_b64))
    assert claims["aud"] == f"https://login.microsoftonline.com/{settings.tenant_id}/oauth2/v2.0/token"
    assert claims["iss"] == claims["sub"] == settings.client_id
    assert claims["nbf"] == claims["iat"] == 1_800_000_000
    assert claims["exp"] - claims["nbf"] == 600


def test_jti_is_unique(settings):
    signer = LocalRsaSigner()
    jtis = {
        json.loads(_b64decode(build_client_assertion(settings, signer).split(".")[1]))["jti"]
        for _ in range(5)
    }
    assert len(jtis) == 5


def test_key_vault_signer_signs_sha256_digest(monkeypatch):
    calls = []

    class FakeResult:
        signature = b"sig"

    class FakeCryptographyClient:
        def __init__(self, key_id, credential):
            calls.append(("init", key_id, credential))

        def sign(self, algorithm, digest):
            calls.append(("sign", algorithm, digest))
            return FakeResult()

    monkeypatch.setattr(assertion, "CryptographyClient", FakeCryptographyClient)
    credential = object()
    signer = KeyVaultSigner("https://kv.example/keys/k/v1", credential)

    assert signer.sign(b"header.claims") == b"sig"
    assert calls == [
        ("init", "https://kv.example/keys/k/v1", credential),
        ("sign", assertion.SignatureAlgorithm.rs256, hashlib.sha256(b"header.claims").digest()),
    ]
