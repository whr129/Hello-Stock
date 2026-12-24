#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "${DEPLOY_DIR:-$(dirname "$0")/..}"
backup_dir=${BACKUP_DIR:-"$PWD/backups"}
retention_days=${BACKUP_RETENTION_DAYS:-14}
[[ "$retention_days" =~ ^[0-9]+$ ]]
mkdir -p "$backup_dir"
chmod 700 "$backup_dir"
partial=$(mktemp "$backup_dir/.dump.XXXXXXXX")
trap 'rm -f "$partial"' EXIT
archive="$backup_dir/news_agent_$(date -u +%Y%m%dT%H%M%SZ)_${partial##*.}.dump"

docker compose exec -T postgres sh -ec \
  'pg_dump --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format custom' > "$partial"
test -s "$partial"
# Read every data block. Listing just the table of contents misses truncated dumps.
docker compose exec -T postgres pg_restore --exit-on-error --file=/dev/null < "$partial"
mv "$partial" "$archive"
find "$backup_dir" -maxdepth 1 -type f -name 'news_agent_*.dump' -mtime "+$retention_days" -delete
printf '%s\n' "$archive"
