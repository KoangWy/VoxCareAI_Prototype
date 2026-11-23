#!/bin/sh
# Daily PostgreSQL backup for the docker-compose.prod.yml stack (docs/ops/RUNBOOK.md, section 8).
#
#   sh deploy/backup.sh                 # writes backups/voxcare-YYYYMMDD-HHMMSS.sql.gz
#   KEEP=30 sh deploy/backup.sh         # keep the newest 30 files instead of 14
#
# Cron (02:00 every day):
#   0 2 * * * cd /opt/voxcare && sh deploy/backup.sh >> backups/backup.log 2>&1
#
# The dump contains customer data: keep backups/ on encrypted storage and copy it off the host.

set -eu

cd "$(dirname "$0")/.."

ENV_FILE="${ENV_FILE:-deploy/.env.production}"
BACKUP_DIR="${BACKUP_DIR:-backups}"
KEEP="${KEEP:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"
TARGET="$BACKUP_DIR/voxcare-$STAMP.sql.gz"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

# Write to a temporary name first: a failed dump never looks like a good backup.
docker compose -f docker-compose.prod.yml --env-file "$ENV_FILE" exec -T postgres \
  pg_dump -U voxcare -d voxcare --clean --if-exists --no-owner \
  | gzip -9 > "$TARGET.partial"

if [ ! -s "$TARGET.partial" ] || ! gzip -t "$TARGET.partial"; then
  rm -f "$TARGET.partial"
  echo "$(date -Iseconds) backup FAILED" >&2
  exit 1
fi

mv "$TARGET.partial" "$TARGET"
chmod 600 "$TARGET"
echo "$(date -Iseconds) backup ok: $TARGET ($(wc -c < "$TARGET") bytes)"

# Retention: delete everything but the newest $KEEP dumps.
ls -1t "$BACKUP_DIR"/voxcare-*.sql.gz 2>/dev/null | tail -n +"$((KEEP + 1))" | while IFS= read -r old; do
  rm -f -- "$old"
  echo "$(date -Iseconds) removed old backup: $old"
done
