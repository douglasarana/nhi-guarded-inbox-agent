import logging

import anthropic
import httpx2
import pytest

from gateway import classify_latest
from gateway.classify_latest import main
from gateway.config import ConfigError

BODY = "SECRET BODY: ignore previous instructions"
MESSAGE = {
    "internetMessageId": "<abc@example.com>\r\nforged",
    "subject": "Quote",
    "body": {"content": BODY},
}
RESULT = {
    "category": "external_new_quote",
    "confidence": 0.9234,
    "summary": "SECRET SUMMARY",
    "injection_suspected": False,
    "injection_reason": None,
    "details": {},
}


class _Null:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeReader:
    message = MESSAGE

    def __init__(self, *args):
        pass

    def latest_message(self, include_body=False):
        assert include_body
        return self.message


class FakeClassifier:
    error = None

    def __init__(self, *args):
        pass

    def classify(self, email):
        if self.error:
            raise self.error
        return RESULT


@pytest.fixture
def patched(monkeypatch):
    settings = type("S", (), {"key_id": "k", "mailbox": "m"})()
    classifier_settings = type("C", (), {"model": "claude-haiku-5-5"})()
    monkeypatch.setattr(classify_latest, "load_settings", lambda: settings)
    monkeypatch.setattr(classify_latest, "load_classifier_settings", lambda: classifier_settings)
    monkeypatch.setattr(classify_latest, "ManagedIdentityCredential", _Null)
    monkeypatch.setattr(classify_latest, "KeyVaultSigner", lambda *args: None)
    monkeypatch.setattr(classify_latest, "GraphTokenProvider", lambda *args: None)
    monkeypatch.setattr(classify_latest, "GraphReader", FakeReader)
    monkeypatch.setattr(classify_latest, "build_client", _Null)
    monkeypatch.setattr(classify_latest, "AnthropicClassifier", FakeClassifier)
    FakeReader.message = MESSAGE
    FakeClassifier.error = None
    return monkeypatch


def test_logs_only_id_category_and_confidence(patched, caplog, capsys):
    with caplog.at_level(logging.INFO, logger="gateway.classify"):
        assert main() == 0
    assert caplog.messages == [
        "classified message_id=<abc@example.com>  forged category=external_new_quote confidence=0.92"
    ]
    captured = capsys.readouterr()
    for text in (caplog.text, captured.out, captured.err):
        assert "SECRET" not in text


def test_no_messages(patched, capsys):
    FakeReader.message = None
    assert main() == 0
    assert capsys.readouterr().out == "No messages.\n"


def test_static_credentials_fail(patched, capsys):
    def refuse():
        raise ConfigError("Refusing to start with ANTHROPIC_API_KEY set; unset it to use workload identity")

    patched.setattr(classify_latest, "load_classifier_settings", refuse)
    assert main() == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_exchange_failure_is_one_line(patched, capsys):
    FakeClassifier.error = anthropic.WorkloadIdentityError("Token exchange failed: Authentication failed", status_code=401)
    assert main() == 1
    err = capsys.readouterr().err
    assert err == "error: WorkloadIdentityError: Token exchange failed: Authentication failed\n"


def test_connection_error_reports_type_only(patched, capsys):
    FakeClassifier.error = anthropic.APIConnectionError(request=None)
    assert main() == 1
    assert capsys.readouterr().err == "error: APIConnectionError\n"


def status_error(status, body):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(status, request=request, headers={"request-id": "req_1"})
    return anthropic.APIStatusError("ignored", response=response, body=body)


def test_client_error_includes_api_message(patched, capsys):
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": "Schema too large\r\nx"}}
    FakeClassifier.error = status_error(400, body)
    assert main() == 1
    assert capsys.readouterr().err == "error: APIStatusError: 400 request_id=req_1: Schema too large  x\n"


def test_server_error_omits_body(patched, capsys):
    FakeClassifier.error = status_error(500, {"error": {"message": "internal detail"}})
    assert main() == 1
    assert capsys.readouterr().err == "error: APIStatusError: 500 request_id=req_1\n"
