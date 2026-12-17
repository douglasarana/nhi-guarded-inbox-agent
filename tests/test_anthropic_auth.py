import json
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from anthropic import WorkloadIdentityError

from gateway.anthropic_auth import EntraIdentityToken, FederatedCredentials, build_client
from gateway.config import ConfigError, load_classifier_settings

REPO_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"
SETTINGS = load_classifier_settings(REPO_CONFIG, environ={})


class FakeCredential:
    created = []

    def __init__(self):
        self.scopes = []
        self.closed = False
        FakeCredential.created.append(self)

    def get_token(self, *scopes):
        self.scopes.append(scopes)
        return SimpleNamespace(token=f"entra-jwt-{len(FakeCredential.created)}")

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def reset_credentials():
    FakeCredential.created = []


def token_endpoint(statuses):
    requests = []
    pending = list(statuses)

    def handler(request):
        requests.append(json.loads(request.content))
        status = pending.pop(0)
        if status == 200:
            return httpx2.Response(
                200, json={"access_token": "sk-ant-oat01-test", "token_type": "Bearer", "expires_in": 600}
            )
        return httpx2.Response(
            status, json={"type": "error", "error": {"type": "authentication_error", "message": "Authentication failed"}}
        )

    return httpx2.Client(transport=httpx2.MockTransport(handler)), requests


def test_entra_token_uses_audience():
    credential = FakeCredential()
    assert EntraIdentityToken(credential, SETTINGS.audience)() == "entra-jwt-1"
    assert credential.scopes == [(SETTINGS.audience,)]


def test_exchange_sends_federation_fields():
    client, requests = token_endpoint([200])
    credentials = FederatedCredentials(SETTINGS, FakeCredential, client)
    assert credentials().token == "sk-ant-oat01-test"
    assert requests[0]["assertion"] == "entra-jwt-1"
    assert requests[0]["federation_rule_id"] == SETTINGS.federation_rule_id
    assert requests[0]["organization_id"] == SETTINGS.organization_id
    assert requests[0]["service_account_id"] == SETTINGS.service_account_id
    assert "workspace_id" not in requests[0]


def test_401_retries_once_with_new_credential():
    client, requests = token_endpoint([401, 200])
    credentials = FederatedCredentials(SETTINGS, FakeCredential, client)
    assert credentials().token == "sk-ant-oat01-test"
    assert [r["assertion"] for r in requests] == ["entra-jwt-1", "entra-jwt-2"]
    assert FakeCredential.created[0].closed


def test_401_twice_raises_with_hint():
    client, requests = token_endpoint([401, 401])
    credentials = FederatedCredentials(SETTINGS, FakeCredential, client)
    with pytest.raises(WorkloadIdentityError) as exc:
        credentials()
    assert exc.value.status_code == 401
    assert "authentication history" in str(exc.value)
    assert "entra-jwt" not in str(exc.value)
    assert len(requests) == 2


def test_other_errors_are_not_retried():
    client, requests = token_endpoint([400])
    credentials = FederatedCredentials(SETTINGS, FakeCredential, client)
    with pytest.raises(WorkloadIdentityError) as exc:
        credentials()
    assert exc.value.status_code == 400
    assert len(requests) == 1


@pytest.mark.parametrize("name", ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"])
def test_build_client_refuses_static_credentials(name):
    with pytest.raises(ConfigError):
        build_client(SETTINGS, FederatedCredentials(SETTINGS, FakeCredential), environ={name: "x"})


def test_build_client_uses_federated_credentials(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    client = build_client(SETTINGS, FederatedCredentials(SETTINGS, FakeCredential), environ={})
    assert client.api_key is None
