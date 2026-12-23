import re
from pathlib import Path

import pytest

from gateway.db import MAX_ATTEMPTS, Store

DB = Path(__file__).resolve().parent.parent / "db"
SCHEMA = (DB / "schema.sql").read_text() + (DB / "002_reply_drafts.sql").read_text()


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

    def fetchall(self):
        rows, self._conn.rows = self._conn.rows, []
        return rows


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


def _grants(table):
    return re.findall(rf"GRANT ([A-Z, ]+) ON {table} TO dial_gateway", SCHEMA)


def test_audit_log_is_append_only_for_gateway():
    assert _grants("audit_log") == ["SELECT, INSERT"]


def test_gateway_cannot_delete_processed_messages():
    assert _grants("processed_messages") == ["SELECT, INSERT, UPDATE"]


def test_stuck_lists_only_old_processing_messages():
    conn = FakeConn(rows=[("<a@x>",), ("<b@x>",)])
    assert Store(conn, "nhi1").stuck(15) == ["<a@x>", "<b@x>"]
    sql, params = conn.calls[0]
    assert "status = 'processing'" in sql
    assert "make_interval(mins => %s)" in sql
    assert params == (15,)


def test_gateway_cannot_delete_reply_drafts():
    assert _grants("reply_drafts") == ["SELECT, INSERT, UPDATE"]


def test_decide_only_moves_pending_drafts():
    conn = FakeConn(rows=[("<a@x>",)])
    store = Store(conn, "nhi1")
    assert store.decide("<a@x>", "approved", "U1") is True
    assert store.decide("<a@x>", "approved", "U1") is False
    sql, params = conn.calls[0]
    assert "WHERE message_id = %s AND status = 'pending'" in sql
    assert params == ("approved", "U1", "<a@x>")
    with pytest.raises(ValueError):
        store.decide("<a@x>", "sent", "U1")


def test_update_body_only_on_pending_drafts():
    conn = FakeConn()
    assert Store(conn, "nhi1").update_body("<a@x>", "new text") is False
    assert "AND status = 'pending'" in conn.calls[0][0]
