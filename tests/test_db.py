import re
from pathlib import Path

import pytest

from gateway.db import MAX_ATTEMPTS, Store

SCHEMA = (Path(__file__).resolve().parent.parent / "db" / "schema.sql").read_text()


class FakeCursor:
    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self._conn.calls.append((" ".join(sql.split()), params))

    def fetchone(self):
        return self._conn.rows.pop(0) if self._conn.rows else None


class FakeConn:
    def __init__(self, rows=None):
        self.calls = []
        self.rows = list(rows or [])

    def cursor(self):
        return FakeCursor(self)


def test_claim_new_message_returns_true():
    conn = FakeConn(rows=[("<a@x>",)])
    assert Store(conn, "nhi1").claim("<a@x>", "2026-12-17T04:15:30Z") is True
    sql, params = conn.calls[0]
    assert "ON CONFLICT (message_id) DO UPDATE" in sql
    assert "processed_messages.status = 'failed'" in sql
    assert params == ("<a@x>", "2026-12-17T04:15:30Z", MAX_ATTEMPTS)


def test_claim_already_processed_returns_false():
    assert Store(FakeConn(), "nhi1").claim("<a@x>", None) is False


def test_finish_writes_result():
    conn = FakeConn()
    Store(conn, "nhi1").finish("<a@x>", "done", "external_new_quote", "sales_quotes", "123")
    sql, params = conn.calls[0]
    assert sql.startswith("UPDATE processed_messages")
    assert params == ("done", "external_new_quote", "sales_quotes", "123", "<a@x>")


def test_finish_rejects_unknown_status():
    with pytest.raises(ValueError):
        Store(FakeConn(), "nhi1").finish("<a@x>", "processing")


def test_audit_inserts_with_actor():
    conn = FakeConn()
    Store(conn, "nhi1").audit("classified", "ok", "<a@x>", {"category": "external_new_quote"})
    sql, params = conn.calls[0]
    assert sql.startswith("INSERT INTO audit_log")
    assert params[:4] == ("nhi1", "classified", "ok", "<a@x>")
    assert params[4].obj == {"category": "external_new_quote"}


def test_audit_defaults_to_empty_details():
    conn = FakeConn()
    Store(conn, "nhi1").audit("request_rejected", "denied")
    assert conn.calls[0][1][4].obj == {}


def _grants(table):
    return re.findall(rf"GRANT ([A-Z, ]+) ON {table} TO dial_gateway", SCHEMA)


def test_audit_log_is_append_only_for_gateway():
    assert _grants("audit_log") == ["SELECT, INSERT"]


def test_gateway_cannot_delete_processed_messages():
    assert _grants("processed_messages") == ["SELECT, INSERT, UPDATE"]


def test_schema_sets_no_password():
    assert "PASSWORD" not in SCHEMA.upper()
