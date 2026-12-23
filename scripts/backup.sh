#!/usr/bin/env bash
set -euo pipefail
umask 077

DIR=/var/backups/dial-agent
CONTAINER=dial-postgres-postgres-1
FILE="$DIR/dial_agent-$(date +%F).dump"

install -d -o root -g root -m 700 "$DIR"
docker exec "$CONTAINER" pg_dump -U postgres -Fc dial_agent > "$FILE.partial"
mv "$FILE.partial" "$FILE"
find "$DIR" -maxdepth 1 -name 'dial_agent-*.dump' -mtime +6 -delete
echo "Backup written: $FILE ($(stat -c %s "$FILE") bytes)"
