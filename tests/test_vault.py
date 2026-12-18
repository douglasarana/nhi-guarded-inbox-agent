from types import SimpleNamespace

import pytest

from gateway.config import ConfigError
from gateway.vault import load_secrets


class FakeSecretClient:
    def __init__(self, store):
        self.store = store
        self.closed = False

    def __call__(self, vault_url, credential):
        self.vault_url = vault_url
        self.credential = credential
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True
        return False

    def get_secret(self, name):
        return SimpleNamespace(value=self.store[name])


def test_loads_secrets_by_key():
    client = FakeSecretClient({"gateway-hmac-secret": "h", "monday-api-token": "m"})
    values = load_secrets(
        "https://kv.example", "cred", {"hmac": "gateway-hmac-secret", "monday": "monday-api-token"}, client
    )
    assert values == {"hmac": "h", "monday": "m"}
    assert client.vault_url == "https://kv.example"
    assert client.credential == "cred"
    assert client.closed


def test_empty_secret_fails_without_value_in_message():
    client = FakeSecretClient({"gateway-hmac-secret": ""})
    with pytest.raises(ConfigError, match="gateway-hmac-secret"):
        load_secrets("https://kv.example", "cred", {"hmac": "gateway-hmac-secret"}, client)
    assert client.closed
