from gateway import read_latest
from gateway.read_latest import format_message, main


def test_format_message():
    message = {
        "subject": "Quote\x1b[31m request\r\n",
        "from": {"emailAddress": {"name": "Ana", "address": "ana@example.com"}},
        "receivedDateTime": "2026-12-12T10:00:00Z",
    }
    assert format_message(message) == (
        "Subject: Quote [31m request  \n"
        "From: Ana <ana@example.com>\n"
        "Received: 2026-12-12T10:00:00Z"
    )


def test_format_message_missing_fields():
    assert format_message({}) == "Subject: \nFrom:  <>\nReceived: "


class _NullCredential:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_main_reports_permission_error_in_one_line(monkeypatch, capsys):
    denied = "/var/opt/azcmagent/tokens/x.key"

    class DeniedReader:
        def __init__(self, *args):
            pass

        def latest_message(self):
            raise PermissionError(13, "Permission denied", denied)

    monkeypatch.setattr(read_latest, "load_settings", lambda: type("S", (), {"key_id": "k", "mailbox": "m"})())
    monkeypatch.setattr(read_latest, "ManagedIdentityCredential", _NullCredential)
    monkeypatch.setattr(read_latest, "KeyVaultSigner", lambda *args: None)
    monkeypatch.setattr(read_latest, "GraphTokenProvider", lambda *args: None)
    monkeypatch.setattr(read_latest, "GraphReader", DeniedReader)

    assert main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"error: PermissionError: [Errno 13] Permission denied: '{denied}'\n"
