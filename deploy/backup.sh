#!/bin/sh
# Nightly full backup (PostgreSQL + private INEO media + SHA-256 manifest).
# Schedule in cron (e.g. 02:00 daily): ./deploy/backup.sh
# Keeps 30 days locally — ALWAYS copy ./backups off the server too!
set -e
cd "$(dirname "$0")/.."
mkdir -p backups
[ -f .env ] && . ./.env

STAMP=$(date +%F_%H%M)
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

mkdir -p "$TMP_DIR/db" "$TMP_DIR/media"
docker compose exec -T db pg_dump -U "${POSTGRES_USER:-compta}" -Fc "${POSTGRES_DB:-compta}" > "$TMP_DIR/db/database.dump"
docker compose exec -T web tar -C /data/media -cf - . 2>/dev/null | tar -C "$TMP_DIR/media" -xf - || true

OUT="backups/compta_${STAMP}.tar.gz"
(cd "$TMP_DIR" && sha256sum db/database.dump > SHA256SUMS && tar -czf - SHA256SUMS db media) > "$OUT"
echo "Backup OK: $OUT ($(wc -c < "$OUT") bytes)"
find backups -name 'compta_*.tar.gz' -mtime +30 -delete
