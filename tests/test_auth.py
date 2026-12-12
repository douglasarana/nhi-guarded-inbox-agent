from pathlib import Path

import pytest

from gateway import auth
from gateway.auth import GRAPH_SCOPE, GraphTokenProvider, TokenError
from gateway.config import load_settings

REPO_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"


class FakeSigner:
    def sign(self, data: bytes) -> bytes:
        return b"signature"


def _install_fake_msal(monkeypatch, result):
    captured = {}

    class FakeApp:
        def __init__(self, client_id, authority, client_credential):
            captured.update(client_id=client_id, authority=authority, client_credential=client_credential)

        def acquire_token_for_client(self, scopes):
            captured["scopes"] = scopes
            return result

    monkeypatch.setattr(auth.msal, "ConfidentialClientApplication", FakeApp)
    return captured


@pytest.fixture
def settings():
    return load_settings(REPO_CONFIG, environ={})


def test_returns_access_token(monkeypatch, settings):
    captured = _install_fake_msal(monkeypatch, {"access_token": "tok", "token_type": "Bearer"})
    provider = GraphTokenProvider(settings, FakeSigner())

    assert provider.get_token() == "tok"
    assert captured["client_id"] == settings.client_id
    assert captured["authority"] == f"https://login.microsoftonline.com/{settings.tenant_id}"
    assert captured["scopes"] == [GRAPH_SCOPE]
    assert set(captured["client_credential"]) == {"client_assertion"}
    assertion = captured["client_credential"]["client_assertion"]()
    assert assertion.count(".") == 2


def test_error_shows_only_code_and_description(monkeypatch, settings):
    _install_fake_msal(
        monkeypatch,
        {
            "error": "invalid_client",
            "error_description": "AADSTS700027: bad assertion",
            "correlation_id": "secret-ish-correlation",
            "access_token": "",
        },
    )
    provider = GraphTokenProvider(settings, FakeSigner())

    with pytest.raises(TokenError) as exc:
        provider.get_token()
    assert str(exc.value) == "invalid_client: AADSTS700027: bad assertion"
