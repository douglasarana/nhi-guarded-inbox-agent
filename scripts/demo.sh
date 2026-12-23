#!/usr/bin/env bash
set -euo pipefail

REPO=/home/claude/projects/nhi-guarded-inbox-agent
TARGET=/opt/dial-agent
USAGE="usage: demo.sh <email name> [commit] | demo.sh --set <set name> [commit]"

repo() { sudo -u claude git -C "$REPO" "$@"; }

if [[ ${1:-} == --set ]]; then
  NAME=${2:?$USAGE}
  COMMIT=${3:-HEAD}
  [[ $NAME =~ ^[a-z0-9-]+$ ]] || { echo "Bad set name: $NAME" >&2; exit 1; }
  mapfile -t paths < <(repo ls-tree --name-only "$COMMIT" "demo/emails/$NAME/" | grep '\.txt$')
else
  NAME=${1:?$USAGE}
  COMMIT=${2:-HEAD}
  [[ $NAME =~ ^[a-z0-9-]+$ ]] || { echo "Bad email name: $NAME" >&2; exit 1; }
  paths=("demo/emails/$NAME.txt")
fi
(( ${#paths[@]} )) || { echo "No demo emails found for $NAME" >&2; exit 1; }

read -r -p "SMTP host [smtp.gmail.com]: " host < /dev/tty
read -r -p "SMTP user (sender address): " user < /dev/tty

cd "$TARGET"
mapfile -t ids < <(
  for path in "${paths[@]}"; do repo show "$COMMIT:$path"; printf '\0'; done |
    "$TARGET/.venv/bin/python" -m gateway.demo_send "${host:-smtp.gmail.com}" "$user"
)
(( ${#ids[@]} == ${#paths[@]} )) || { echo "Sending failed" >&2; exit 1; }
for i in "${!paths[@]}"; do echo "Sent $(basename "${paths[$i]}" .txt) with Message-ID ${ids[$i]}"; done

query() {
  printf '%s\n' "$2" | sudo docker exec -i dial-postgres-postgres-1 psql -U postgres -d dial_agent -v mid="$1" "${@:3}"
}

for attempt in $(seq 1 12); do
  sleep 15
  echo "Poll $attempt: running one cycle"
  "$TARGET/scripts/deploy.sh" --now > /dev/null || true
  waiting=0
  for id in "${ids[@]}"; do
    status=$(query "$id" "SELECT status FROM processed_messages WHERE message_id = :'mid';" -tA)
    [[ -n $status && $status != processing ]] || waiting=$((waiting + 1))
  done
  (( waiting == 0 )) && break
done

printf '\n%-22s | %-14s | %-26s | %-12s | %s\n' email status category monday draft
for i in "${!ids[@]}"; do
  row=$(query "${ids[$i]}" "SELECT p.status, coalesce(p.category, '-'), coalesce(p.monday_item_id, '-'), coalesce(d.status, '-')
    FROM processed_messages p LEFT JOIN reply_drafts d USING (message_id) WHERE p.message_id = :'mid';" -tA -F $'\t')
  IFS=$'\t' read -r status category item draft <<< "${row:-not received}"
  printf '%-22s | %-14s | %-26s | %-12s | %s\n' "$(basename "${paths[$i]}" .txt)" "$status" "${category:--}" "${item:--}" "${draft:--}"
done

if (( ${#ids[@]} == 1 )); then
  query "${ids[0]}" "SELECT at, event, outcome, details FROM audit_log WHERE message_id = :'mid' ORDER BY id;"
fi
echo
echo "Draft pending: approve, edit, reject or escalate it in Slack. Not received: check the Exchange quarantine."
