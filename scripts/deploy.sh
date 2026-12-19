#!/usr/bin/env bash
set -euo pipefail

REPO=/home/claude/projects/nhi-guarded-inbox-agent
TARGET=/opt/dial-agent
UNIT=/etc/systemd/system/dial-gateway.service

repo() { sudo -u claude git -C "$REPO" "$@"; }

COMMIT=$(repo rev-parse --verify "${1:?usage: deploy.sh <commit>}^{commit}")
repo log -1 --format='%h %ad %s' --date=short "$COMMIT"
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

repo show "$COMMIT:infra/dial-gateway.service" | sudo tee "$UNIT" > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable -q dial-gateway
since=$(date '+%Y-%m-%d %H:%M:%S')
sudo systemctl restart dial-gateway

for _ in $(seq 30); do
  if sudo journalctl -u dial-gateway --since "$since" --no-pager | grep -q "listening on"; then
    echo "Deployed $(repo rev-parse --short "$COMMIT"); gateway is listening."
    exit 0
  fi
  sleep 1
done
echo "Gateway did not start; last log lines:" >&2
sudo journalctl -u dial-gateway -n 20 --no-pager >&2
exit 1
