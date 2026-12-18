\set ON_ERROR_STOP on

BEGIN;

CREATE TABLE processed_messages (
    message_id text PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('processing', 'done', 'pending_review', 'skipped', 'failed')),
    attempts integer NOT NULL DEFAULT 1 CHECK (attempts > 0),
    category text,
    board_key text,
    monday_item_id text,
    received_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT now(),
    actor text NOT NULL,
    event text NOT NULL,
    outcome text NOT NULL,
    message_id text,
    details jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX audit_log_message_id_idx ON audit_log (message_id);

CREATE ROLE dial_gateway LOGIN;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO dial_gateway;
GRANT SELECT, INSERT, UPDATE ON processed_messages TO dial_gateway;
GRANT SELECT, INSERT ON audit_log TO dial_gateway;

COMMIT;
