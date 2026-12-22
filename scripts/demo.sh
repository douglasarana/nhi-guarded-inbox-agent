#!/usr/bin/env bash
set -euo pipefail

REPO=/home/claude/projects/nhi-guarded-inbox-agent
TARGET=/opt/dial-agent
CASE=${1:?usage: demo.sh <email name> [commit]}
COMMIT=${2:-HEAD}
[[ $CASE =~ ^[a-z0-9-]+$ ]] || { echo "Bad email name: $CASE" >&2; exit 1; }

email=$(sudo -u claude git -C "$REPO" show "$COMMIT:demo/emails/$CASE.txt")
read -r -p "SMTP host [smtp.gmail.com]: " host < /dev/tty
read -r -p "SMTP user (sender address): " user < /dev/tty

cd "$TARGET"
message_id=$(printf '%s\n' "$email" | "$TARGET/.venv/bin/python" -m gateway.demo_send "${host:-smtp.gmail.com}" "$user")
echo "Sent $CASE with Message-ID $message_id"

query() {
  printf '%s\n' "$1" | sudo docker exec -i dial-postgres-postgres-1 psql -U postgres -d dial_agent -v mid="$message_id" "${@:2}"
}

for attempt in $(seq 1 12); do
  sleep 15
  echo "Poll $attempt: asking the gateway to read quotes@"
  sudo -u svc-dial-agent env \
    IDENTITY_ENDPOINT=http://localhost:40342/metadata/identity/oauth2/token \
    IMDS_ENDPOINT=http://localhost:40342 \
    "$TARGET/.venv/bin/python" -m gateway.trigger < /dev/null || true
  status=$(query "SELECT status FROM processed_messages WHERE message_id = :'mid';" -tA)
  [[ -n $status && $status != processing ]] && break
done

query "SELECT status, category, board_key, monday_item_id FROM processed_messages WHERE message_id = :'mid';"
query "SELECT at, event, outcome, details FROM audit_log WHERE message_id = :'mid' ORDER BY id;"
case ${status:-} in
  done) echo "Result: Monday task created (see the item above)." ;;
  pending_review) echo "Result: no Monday task; a human review card was sent to Slack." ;;
  skipped) echo "Result: no action for this category." ;;
  "") echo "Result: the email did not reach quotes@ in 3 minutes; check the quarantine." ;;
  *) echo "Result: $status; see journalctl -u dial-gateway -n 50." ;;
esac
