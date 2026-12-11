#!/bin/sh
# Usage: ./deploy/restore.sh backups/compta_2026-12-01_0200.tar.gz --yes
# Verifies SHA-256 checksums, then REPLACES PostgreSQL database and /data/media.
set -e
cd "$(dirname "$0")/.."
[ -f .env ] && . ./.env

ARCHIVE="$1"
CONFIRM="$2"
[ -f "$ARCHIVE" ] || { echo "Usage: $0 <archive.tar.gz> --yes"; exit 1; }
[ "$CONFIRM" = "--yes" ] || { echo "Refused: pass --yes to confirm overwriting database and media."; exit 1; }

TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

tar -xzf "$ARCHIVE" -C "$TMP_DIR"
(cd "$TMP_DIR" && sha256sum -c SHA256SUMS)

docker compose exec -T db pg_restore -U "${POSTGRES_USER:-compta}" -d "${POSTGRES_DB:-compta}" \
  --clean --if-exists --no-owner --no-privileges < "$TMP_DIR/db/database.dump"

if [ -d "$TMP_DIR/media" ]; then
  docker compose exec -T web sh -c 'rm -rf /data/media/* && tar -C /data/media -xf -' < <(tar -C "$TMP_DIR/media" -cf - .)
fi
echo "Restore OK from $ARCHIVE"
