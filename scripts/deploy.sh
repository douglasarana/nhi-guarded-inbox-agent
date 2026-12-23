#!/usr/bin/env bash
set -euo pipefail

REPO=/home/claude/projects/nhi-guarded-inbox-agent
TARGET=/opt/dial-agent
UNITS=/etc/systemd/system
USAGE="usage: deploy.sh <commit> [--interval 15min] | deploy.sh --now"

repo() { sudo -u claude git -C "$REPO" "$@"; }

if [[ ${1:-} == --now ]]; then
  since=$(date '+%Y-%m-%d %H:%M:%S')
  status=0
  sudo systemctl start dial-cycle.service || status=$?
  sudo journalctl -u dial-cycle --since "$since" --no-pager -o cat
  exit $status
fi

COMMIT=$(repo rev-parse --verify "${1:?$USAGE}^{commit}")
INTERVAL=15min
if [[ ${2:-} == --interval ]]; then INTERVAL=${3:?$USAGE}; fi
[[ $INTERVAL =~ ^[1-9][0-9]*(min|h)$ ]] || { echo "Bad interval: $INTERVAL (use e.g. 15min or 1h)" >&2; exit 1; }
repo log -1 --format='%h %ad %s' --date=short "$COMMIT"
echo "Cycle interval: $INTERVAL"
read -r -p "Deploy this commit? [y/N] " answer < /dev/tty
[[ $answer == [yY] ]] || { echo "Aborted."; exit 1; }

sudo install -d -o root -g root -m 755 "$TARGET"
sudo rm -rf "$TARGET/gateway" "$TARGET/schemas" "$TARGET/scripts"
repo archive "$COMMIT" gateway schemas scripts requirements.txt config.toml | sudo tar -x -C "$TARGET" --no-same-owner
for path in gateway schemas scripts requirements.txt config.toml; do
  sudo chown -R root:root "$TARGET/$path"
  sudo chmod -R u=rwX,go=rX "$TARGET/$path"
done

[[ -x $TARGET/.venv/bin/python ]] || sudo python3 -m venv "$TARGET/.venv"
sudo "$TARGET/.venv/bin/pip" install --require-virtualenv -q -r "$TARGET/requirements.txt"

if sudo -u svc-dial-agent test -w "$TARGET/gateway" || sudo -u svc-dial-agent test -w "$TARGET/config.toml"; then
  echo "BAD: svc-dial-agent can write the deployed code or config" >&2
  exit 1
fi

for unit in dial-gateway.service dial-cycle.service dial-backup.service dial-backup.timer; do
  repo show "$COMMIT:infra/$unit" | sudo tee "$UNITS/$unit" > /dev/null
done
repo show "$COMMIT:infra/dial-cycle.timer" | sed "s/^OnUnitActiveSec=.*/OnUnitActiveSec=$INTERVAL/" | sudo tee "$UNITS/dial-cycle.timer" > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable -q dial-gateway
since=$(date '+%Y-%m-%d %H:%M:%S')
sudo systemctl restart dial-gateway

for _ in $(seq 30); do
  if sudo journalctl -u dial-gateway --since "$since" --no-pager | grep -q "listening on"; then
    sudo systemctl enable -q dial-cycle.timer dial-backup.timer
    sudo systemctl restart dial-cycle.timer dial-backup.timer
    echo "Deployed $(repo rev-parse --short "$COMMIT"); gateway is listening; cycle every $INTERVAL."
    exit 0
  fi
  sleep 1
done
echo "Gateway did not start; last log lines:" >&2
sudo journalctl -u dial-gateway -n 20 --no-pager >&2
exit 1
