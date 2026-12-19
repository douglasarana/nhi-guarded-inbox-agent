from types import SimpleNamespace

import httpx

from gateway import trigger
from gateway.signature import Verifier


class NullCredential:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_trigger_sends_request_the_gateway_accepts(monkeypatch, capsys):
    sent = []

    def post(url, content, headers, timeout):
        sent.append((url, content, headers))
        return httpx.Response(200, json={"processed": {}}, request=httpx.Request("POST", url))

    monkeypatch.setattr(trigger, "load_settings", lambda: SimpleNamespace(key_vault_url="https://kv"))
    monkeypatch.setattr(
        trigger,
        "load_service_settings",
        lambda: SimpleNamespace(server={"host": "172.17.0.1", "port": 8787}, secrets={"hmac": "gateway-hmac-secret"}),
    )
    monkeypatch.setattr(trigger, "ManagedIdentityCredential", NullCredential)
    monkeypatch.setattr(trigger, "load_secrets", lambda url, credential, names: {"hmac": "s3cret"})
    monkeypatch.setattr(trigger.httpx, "post", post)

    assert trigger.main() == 0
    url, body, headers = sent[0]
    assert url == "http://172.17.0.1:8787/v1/process"
    Verifier("s3cret").verify(
        headers["X-Gateway-Timestamp"], headers["X-Gateway-Signature"], "POST", "/v1/process", body
    )
    assert "s3cret" not in capsys.readouterr().out
