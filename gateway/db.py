from psycopg.types.json import Jsonb

MAX_ATTEMPTS = 3

CLAIM_SQL = """
INSERT INTO processed_messages (message_id, status, attempts, received_at)
VALUES (%s, 'processing', 1, %s)
ON CONFLICT (message_id) DO UPDATE
SET status = 'processing', attempts = processed_messages.attempts + 1, updated_at = now()
WHERE processed_messages.status = 'failed' AND processed_messages.attempts < %s
RETURNING message_id
"""

FINISH_SQL = """
UPDATE processed_messages
SET status = %s, category = %s, board_key = %s, monday_item_id = %s, updated_at = now()
WHERE message_id = %s
"""

AUDIT_SQL = """
INSERT INTO audit_log (actor, event, outcome, message_id, details)
VALUES (%s, %s, %s, %s, %s)
"""

STUCK_SQL = """
SELECT message_id FROM processed_messages
WHERE status = 'processing' AND updated_at < now() - make_interval(mins => %s)
ORDER BY updated_at
"""

SAVE_DRAFT_SQL = """
INSERT INTO reply_drafts (message_id, graph_id, to_address, subject, body)
VALUES (%s, %s, %s, %s, %s)
ON CONFLICT (message_id) DO NOTHING
"""

UPDATE_BODY_SQL = """
UPDATE reply_drafts SET body = %s, updated_at = now()
WHERE message_id = %s AND status = 'pending'
RETURNING message_id
"""

DECIDE_SQL = """
UPDATE reply_drafts SET status = %s, decided_by = %s, decided_at = now(), updated_at = now()
WHERE message_id = %s AND status = 'pending'
RETURNING message_id
"""

DECISIONS = ("approved", "rejected", "escalated")

GET_DRAFT_SQL = """
SELECT graph_id, to_address, subject, body, status, slack_ts, decided_by FROM reply_drafts WHERE message_id = %s
"""
DRAFT_COLUMNS = ("graph_id", "to_address", "subject", "body", "status", "slack_ts", "decided_by")

SET_SLACK_TS_SQL = "UPDATE reply_drafts SET slack_ts = %s, updated_at = now() WHERE message_id = %s"

SETTLE_SEND_SQL = """
UPDATE reply_drafts SET status = %s, updated_at = now()
WHERE message_id = %s AND status = 'approved'
"""

LOCK_SQL = "SELECT pg_try_advisory_lock(%s)"
CYCLE_LOCK_ID = 8787

FINAL_STATUSES = ("done", "pending_review", "skipped", "failed")


class Store:
    def __init__(self, conn, actor: str):
        self._conn = conn
        self._actor = actor

    def claim(self, message_id: str, received_at: str | None) -> bool:
        with self._conn.cursor() as cur:
            cur.execute(CLAIM_SQL, (message_id, received_at, MAX_ATTEMPTS))
            return cur.fetchone() is not None

    def try_lock(self) -> bool:
        with self._conn.cursor() as cur:
            cur.execute(LOCK_SQL, (CYCLE_LOCK_ID,))
            return bool(cur.fetchone()[0])

    def stuck(self, minutes: int) -> list[str]:
        with self._conn.cursor() as cur:
            cur.execute(STUCK_SQL, (minutes,))
            return [row[0] for row in cur.fetchall()]

    def finish(
        self,
        message_id: str,
        status: str,
        category: str | None = None,
        board_key: str | None = None,
        monday_item_id: str | None = None,
    ) -> None:
        if status not in FINAL_STATUSES:
            raise ValueError(f"Unknown final status: {status}")
        with self._conn.cursor() as cur:
            cur.execute(FINISH_SQL, (status, category, board_key, monday_item_id, message_id))

    def audit(self, event: str, outcome: str, message_id: str | None = None, details: dict | None = None) -> None:
        with self._conn.cursor() as cur:
            cur.execute(AUDIT_SQL, (self._actor, event, outcome, message_id, Jsonb(details or {})))

    def save_draft(self, message_id: str, graph_id: str, to_address: str, subject: str, body: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute(SAVE_DRAFT_SQL, (message_id, graph_id, to_address, subject, body))

    def update_body(self, message_id: str, body: str) -> bool:
        with self._conn.cursor() as cur:
            cur.execute(UPDATE_BODY_SQL, (body, message_id))
            return cur.fetchone() is not None

    def decide(self, message_id: str, status: str, user: str) -> bool:
        if status not in DECISIONS:
            raise ValueError(f"Unknown decision: {status}")
        with self._conn.cursor() as cur:
            cur.execute(DECIDE_SQL, (status, user, message_id))
            return cur.fetchone() is not None

    def get_draft(self, message_id: str) -> dict | None:
        with self._conn.cursor() as cur:
            cur.execute(GET_DRAFT_SQL, (message_id,))
            row = cur.fetchone()
        return dict(zip(DRAFT_COLUMNS, row)) if row else None

    def set_slack_ts(self, message_id: str, ts: str) -> None:
        with self._conn.cursor() as cur:
            cur.execute(SET_SLACK_TS_SQL, (ts, message_id))

    def settle_send(self, message_id: str, sent: bool) -> None:
        with self._conn.cursor() as cur:
            cur.execute(SETTLE_SEND_SQL, ("sent" if sent else "send_failed", message_id))
