\set ON_ERROR_STOP on

BEGIN;

CREATE TABLE reply_drafts (
    message_id text PRIMARY KEY REFERENCES processed_messages (message_id),
    graph_id text NOT NULL,
    to_address text NOT NULL,
    subject text NOT NULL DEFAULT '',
    body text NOT NULL CHECK (length(body) BETWEEN 1 AND 2000),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'sent', 'send_failed', 'rejected', 'escalated')),
    slack_ts text,
    decided_by text,
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT, UPDATE ON reply_drafts TO dial_gateway;

COMMIT;
