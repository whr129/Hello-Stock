#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "${DEPLOY_DIR:-$(dirname "$0")/..}"
if (( $# == 0 )); then
  backup_dir=${BACKUP_DIR:-"$PWD/backups"}
  retention_days=${BACKUP_RETENTION_DAYS:-7}
elif [[ $# == 3 && $1 == --release && -n "$2" && -n "$3" ]]; then
  backup_dir="$PWD/recovery"
  retention_days=${BACKUP_RETENTION_DAYS:-14}
else
  echo "Expected no arguments or --release SCHEMA POSTGRES_CONTAINER" >&2
  exit 2
fi
[[ "$retention_days" =~ ^[1-9][0-9]*$ && ! -L "$backup_dir" ]]
mkdir -p "$backup_dir"
chmod 700 "$backup_dir"
partial=$(mktemp "$backup_dir/.dump.XXXXXXXX")
trap 'rm -f "$partial" "$partial.sha256"' EXIT
archive="$backup_dir/news_agent_$(date -u +%Y%m%dT%H%M%SZ)_${partial##*.}.dump"

docker compose exec -T postgres sh -ec \
  'pg_dump --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format custom' > "$partial"
test -s "$partial"
digest=$(sha256sum "$partial" | cut -d' ' -f1)
# Read every data block. Listing just the table of contents misses truncated dumps.
docker compose exec -T postgres pg_restore --exit-on-error --file=/dev/null < "$partial"

if [[ ${1:-} == --release ]]; then
  # Use the running pgvector image with fresh storage, no host mounts or network.
  image=$(docker inspect --format '{{.Image}}' "$3")
  if ! restored=$(docker run --rm -i --network none --user postgres --log-driver none \
    --memory 512m --pids-limit 96 --entrypoint sh "$image" -ec '
      initdb -D "$PGDATA" -U postgres >/dev/null
      pg_ctl -D "$PGDATA" -o "-c listen_addresses= -c unix_socket_directories=/tmp" \
        -l /dev/null -w start >/dev/null
      export PGHOST=/tmp PGUSER=postgres
      pg_restore --exit-on-error --no-owner --no-privileges --dbname=postgres
      psql -XAtq -v ON_ERROR_STOP=1 -d postgres -c "SELECT version_num FROM alembic_version"
    ' < "$partial" 2>/dev/null); then
    echo "Isolated PostgreSQL restore failed" >&2
    exit 1
  fi
  [[ "$restored" == "$2" ]] || { echo "Restored schema mismatch" >&2; exit 1; }
fi

printf '%s  %s\n' "$digest" "$partial" | sha256sum -c - >/dev/null
printf '%s  %s\n' "$digest" "$archive" > "$partial.sha256"
mv "$partial.sha256" "$archive.sha256"
mv "$partial" "$archive"
find "$backup_dir" -maxdepth 1 -type f \( -name 'news_agent_*.dump' -o -name 'news_agent_*.dump.sha256' \) \
  -mtime "+$((retention_days - 1))" -delete
printf '%s\n' "$archive"
