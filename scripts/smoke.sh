#!/usr/bin/env bash
set -uo pipefail

cd /opt/dial-agent
sudo -u svc-dial-agent env \
  IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token \
  IMDS_ENDPOINT=http://localhost:40342 \
  /opt/dial-agent/.venv/bin/python -m gateway.trigger
status=$?

query() { sudo docker exec -i dial-postgres-postgres-1 psql -U postgres -d dial_agent -c "$1"; }
query "SELECT updated_at, left(message_id, 40) AS message_id, status, attempts, category, board_key, monday_item_id
       FROM processed_messages ORDER BY updated_at DESC LIMIT 10;"
query "SELECT at, event, outcome, left(message_id, 40) AS message_id, details
       FROM audit_log ORDER BY id DESC LIMIT 10;"
exit $status
