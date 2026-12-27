#!/bin/bash
# UMI Exchange — Database Restore Script
# Usage: bash scripts/restore.sh /var/backups/umi/umi-20260325-030000.sql.gz
#
# The copies made since 2026-12-27 are locked (.sql.gz.age), and the key that opens them is never on the
# server. Given one of those, this script stops nothing and restores nothing: it says how to do it from
# the computer that holds the key.
set -euo pipefail

BACKUP_FILE="${1:-}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/umi}"
DB_CONTAINER="${DB_CONTAINER:-docker-db-1}"

if [ -z "$BACKUP_FILE" ]; then
    echo "Usage: $0 <backup-file>"
    echo ""
    echo "Available backups:"
    shopt -s nullglob
    FOUND=("$BACKUP_DIR"/umi-*.sql.gz "$BACKUP_DIR"/umi-*.sql.gz.age)
    if [ "${#FOUND[@]}" -gt 0 ]; then ls -lh "${FOUND[@]}"; else echo "  No backups found in $BACKUP_DIR/"; fi
    exit 1
fi

if [ ! -f "$BACKUP_FILE" ]; then
    echo "ERROR: File not found: $BACKUP_FILE"
    exit 1
fi

if [[ "$BACKUP_FILE" == *.age ]]; then
    cat <<EOF
This copy is locked, and the key that opens it is not on this server, on purpose. Nothing was changed.
It goes back in from the computer that holds the key. Read "Rollback" in docs/deploy-runbook.md first:
the site has to be stopped and the database emptied before a copy goes in. Then, on that computer:

  scp root@<this server>:$(realpath "$BACKUP_FILE") .
  age -d -i ~/.config/umi/age-identity.txt $(basename "$BACKUP_FILE") | gunzip | ssh root@<this server> "docker exec -i $DB_CONTAINER psql -U umi -d umi_exchange -v ON_ERROR_STOP=1 -q"
EOF
    exit 1
fi

echo "=== UMI Database Restore ==="
echo "File: $BACKUP_FILE"
echo "Size: $(du -h "$BACKUP_FILE" | cut -f1)"
echo ""
echo "WARNING: This will REPLACE the current database."
read -p "Type 'RESTORE' to confirm: " CONFIRM

if [ "$CONFIRM" != "RESTORE" ]; then
    echo "Aborted."
    exit 0
fi

echo "[$(date)] Stopping application..."
docker compose stop app 2>/dev/null || true

echo "[$(date)] Restoring database..."
if command -v docker &> /dev/null && docker ps -q --filter "name=$DB_CONTAINER" | grep -q .; then
    gunzip -c "$BACKUP_FILE" | docker exec -i "$DB_CONTAINER" psql -U umi -d umi_exchange
else
    gunzip -c "$BACKUP_FILE" | psql "${DATABASE_URL:-postgres://umi:umi@localhost:5432/umi_exchange}"
fi

echo "[$(date)] Running migrations (in case schema changed)..."
docker compose exec -T app python manage.py migrate --noinput 2>/dev/null || python manage.py migrate --noinput

echo "[$(date)] Starting application..."
docker compose start app 2>/dev/null || true

echo "[$(date)] Restore complete."
echo "Verify: curl http://localhost:8000/health/"
