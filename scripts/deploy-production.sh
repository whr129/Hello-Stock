#!/usr/bin/env bash
set -Eeuo pipefail

readonly DEPLOY_DIR="${DEPLOY_DIR:-$HOME/news-agent}"
readonly ENV_FILE="$DEPLOY_DIR/.env"
readonly MIN_DISK_KIB="${DEPLOY_MIN_FREE_DISK_KIB:-10485760}"
readonly MIN_TOTAL_MEMORY_KIB="${DEPLOY_MIN_TOTAL_MEMORY_KIB:-3584000}"
readonly MIN_AVAILABLE_MEMORY_KIB="${DEPLOY_MIN_AVAILABLE_MEMORY_KIB:-786432}"
readonly STARTUP_WAIT_SECONDS="${DEPLOY_STARTUP_WAIT_SECONDS:-20}"

log() {
  printf '[deploy] %s\n' "$*"
}

fail() {
  printf '[deploy] ERROR: %s\n' "$*" >&2
  exit 1
}

require_env_value() {
  local key="$1"
  awk -v key="$key" '
    $0 !~ /^[[:space:]]*#/ {
      line = $0
      sub(/^[[:space:]]*/, "", line)
      if (line ~ "^" key "[[:space:]]*=") {
        sub("^" key "[[:space:]]*=[[:space:]]*", "", line)
        if (length(line) > 0 && line != "\"\"" && line != "\047\047") found = 1
      }
    }
    END { exit(found ? 0 : 1) }
  ' "$ENV_FILE" || fail "$key must have a non-empty value in $ENV_FILE"
}

container_id() {
  docker compose --profile app --profile research ps -q "$1"
}

assert_running() {
  local service="$1"
  local id state
  id="$(container_id "$service")"
  [[ -n "$id" ]] || fail "$service has no container after rollout"
  state="$(docker inspect --format '{{.State.Status}}' "$id")"
  [[ "$state" == "running" ]] || fail "$service is $state after rollout"
}

assert_expected_image() {
  local service="$1"
  local id configured_image
  id="$(container_id "$service")"
  configured_image="$(docker inspect --format '{{.Config.Image}}' "$id")"
  [[ "$configured_image" == "$NEWS_AGENT_IMAGE" ]] || \
    fail "$service is using $configured_image instead of $NEWS_AGENT_IMAGE"
}

umask 077
action=${1:-}
candidate=$(cd "$(dirname "$0")/.." && pwd)
[[ "$action" == promote || "$action" == rollback ]] || fail "choose promote or rollback"
[[ -d "$DEPLOY_DIR" ]] || fail "deployment directory does not exist: $DEPLOY_DIR"
cd "$DEPLOY_DIR"
exec 9>.release.lock
flock -n 9 || fail "another release holds the host lock"

if [[ "$action" == rollback ]]; then
  [[ "${2:-}" =~ ^release\.[a-zA-Z0-9]+$ ]] || fail "specify a saved release ID"
  candidate="$DEPLOY_DIR/releases/$2"
  [[ -f "$candidate/manifest" ]] || fail "release is incomplete"
  (cd "$candidate" && sha256sum -c manifest >/dev/null) || fail "release integrity failed"
  if [[ -f "$candidate/config-values.sha256" ]]; then
    config_hash=$(sed '/^[[:space:]]*NEWS_AGENT_IMAGE[[:space:]]*=/d' "$ENV_FILE" | sha256sum | cut -d' ' -f1)
    [[ "$config_hash" == "$(cat "$candidate/config-values.sha256")" ]] || fail "restore the matching private configuration"
    if [[ -f "$candidate/mcp-config.sha256" ]]; then
      sha256sum -c "$candidate/mcp-config.sha256" >/dev/null || fail "restore the matching MCP configuration"
    fi
  else
    sha256sum -c "$candidate/config.sha256" >/dev/null || fail "restore the matching private configuration"
  fi
  NEWS_AGENT_IMAGE=$(cat "$candidate/image")
  export NEWS_AGENT_IMAGE
  EXPECTED_VOLUME=$(cat "$candidate/volume")
fi
[[ -n "${NEWS_AGENT_IMAGE:-}" ]] || fail "NEWS_AGENT_IMAGE is required"
[[ "$NEWS_AGENT_IMAGE" =~ ^ghcr\.io/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$ ]] || \
  fail "NEWS_AGENT_IMAGE must be an immutable ghcr.io image digest"
command -v docker >/dev/null || fail "docker is not installed"
docker compose version >/dev/null 2>&1 || fail "the Docker Compose plugin is not installed"
[[ -f docker-compose.yml ]] || fail "$DEPLOY_DIR/docker-compose.yml is missing"
[[ -f "$ENV_FILE" ]] || fail "$ENV_FILE is missing"
[[ ! -L "$ENV_FILE" ]] || fail "$ENV_FILE must not be a symbolic link"
if env_mode="$(stat -c '%a' "$ENV_FILE" 2>/dev/null)"; then
  :
else
  env_mode="$(stat -f '%Lp' "$ENV_FILE")"
fi
(( (8#$env_mode & 077) == 0 )) || fail "$ENV_FILE must not be accessible by group or others"
require_env_value TELEGRAM_BOT_TOKEN
require_env_value OPENAI_API_KEY
require_env_value POSTGRES_PASSWORD

if (( MIN_TOTAL_MEMORY_KIB > 0 || MIN_AVAILABLE_MEMORY_KIB > 0 )); then
  [[ -r /proc/meminfo ]] || fail "/proc/meminfo is required to validate host memory"
  mem_total_kib="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)"
  mem_available_kib="$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)"
  [[ "$mem_total_kib" -ge "$MIN_TOTAL_MEMORY_KIB" ]] || \
    fail "host has $((mem_total_kib / 1024)) MiB RAM; at least $((MIN_TOTAL_MEMORY_KIB / 1024)) MiB is required"
  [[ "$mem_available_kib" -ge "$MIN_AVAILABLE_MEMORY_KIB" ]] || \
    fail "host has $((mem_available_kib / 1024)) MiB available; at least $((MIN_AVAILABLE_MEMORY_KIB / 1024)) MiB is required"
fi

free_disk_kib="$(df -Pk "$DEPLOY_DIR" | awk 'NR == 2 {print $4}')"
[[ "$free_disk_kib" -ge "$MIN_DISK_KIB" ]] || \
  fail "only $((free_disk_kib / 1024 / 1024)) GiB is free; at least $((MIN_DISK_KIB / 1024 / 1024)) GiB is required"

export NEWS_AGENT_IMAGE
docker compose --profile app --profile research config --quiet || fail "Docker Compose or .env validation failed"

docker info --format '{{json .SecurityOptions}}' | grep -q 'name=rootless' || fail "rootless Docker required"
[[ -n "${EXPECTED_SCHEMA:-}" && -n "${EXPECTED_VOLUME:-}" ]] || fail "verify database revision and volume first"
docker compose --project-directory "$DEPLOY_DIR" -f "$candidate/docker-compose.yml" --profile app config --quiet

sql() {
  docker compose exec -T postgres sh -ec \
    'psql -XAtq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' sh "$1"
}

check_database() {
  local id volume
  id=$(container_id postgres)
  [[ -n "$id" && "$id" == "$postgres_id" ]] || fail "PostgreSQL container identity changed"
  [[ $(docker inspect --format '{{.State.Health.Status}}' "$id") == healthy ]] || fail "PostgreSQL unhealthy"
  volume=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' "$id")
  [[ "$volume" == "$EXPECTED_VOLUME" ]] || fail "wrong PostgreSQL volume"
}

services=(bot scheduler)
mcp_id=$(container_id research-mcp 2>/dev/null || true)
if [[ -n "$mcp_id" ]]; then services+=(research-mcp); fi
if [[ "$action" == rollback && -f "$candidate/services" ]]; then
  saved_services=$(cat "$candidate/services")
  [[ "$saved_services" == "bot scheduler" || "$saved_services" == "bot scheduler research-mcp" ]] || fail "invalid saved services"
  if [[ "$saved_services" != "${services[*]}" ]]; then
    # A failed startup stops all services. Restore the saved set on a cold rollback.
    [[ -z "$mcp_id" && -z "$(container_id bot)" && -z "$(container_id scheduler)" ]] ||
      fail "reconcile active MCP service before rollback"
    services+=(research-mcp)
  fi
fi
if [[ "${services[*]}" == *research-mcp* ]]; then
  [[ -f .env.mcp && ! -L .env.mcp ]] || fail "private MCP configuration is missing"
  docker compose --project-directory "$DEPLOY_DIR" -f "$candidate/docker-compose.yml" --profile app --profile research config --services | grep -x research-mcp >/dev/null || fail "candidate does not support active MCP"
fi

check_drained() {
  local busy
  busy=$(sql "SELECT EXISTS (
    SELECT 1 FROM market_alert_deliveries WHERE status IN ('sending','unknown')
    UNION ALL SELECT 1 FROM market_alert_decisions WHERE status='assessing'
    UNION ALL SELECT 1 FROM runtime_runs WHERE workflow='daily_research_report'
      AND metadata->>'delivery_status' IN ('sending','unknown')
    UNION ALL SELECT 1 FROM job_runs WHERE status='running')")
  [[ "$busy" == f ]] || fail "resolve unfinished jobs, payments or deliveries before continuing"
}

postgres_id=$(container_id postgres)
check_database
schema=$(sql 'SELECT version_num FROM alembic_version')
[[ "$schema" == "$EXPECTED_SCHEMA" ]] || fail "unexpected Alembic revision"
if [[ "$action" == rollback ]]; then
  [[ -f "$candidate/schema" && "$(cat "$candidate/schema")" == "$schema" ]] ||
    fail "rollback requires the same schema; use a compatible release or verified restore"
fi
if [[ "$action" == promote ]]; then
  [[ "${RELEASE_SHA:-}" =~ ^[a-f0-9]{40}$ ]] || fail "expected a release commit"
  docker pull "$NEWS_AGENT_IMAGE"
  revision=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$NEWS_AGENT_IMAGE")
  [[ "$revision" == "$RELEASE_SHA" ]] || fail "image and deployment files differ"
  # Reserve room for both the dump and a disposable restore before pausing writers.
  db_kib=$(sql 'SELECT pg_database_size(current_database()) / 1024')
  free_disk_kib=$(df -Pk "$DEPLOY_DIR" | awk 'NR == 2 {print $4}')
  [[ "$db_kib" =~ ^[0-9]+$ ]] && (( free_disk_kib >= MIN_DISK_KIB + 2 * db_kib )) ||
    fail "insufficient disk space for local backup and restore check"
  if [[ "$schema" == 000[0-9]* || "$schema" == 0010_source_articles ]]; then
    log "Checking historical values before draining writers"
    docker compose --project-directory "$DEPLOY_DIR" -f "$candidate/docker-compose.yml" \
      --profile app run --rm --no-deps --entrypoint python migrate \
      migrations/versions/0011_schema_integrity.py
  fi
  if [[ "$schema" == 0022_retire_focused_roster ]]; then
    log "Checking the company list and headline fingerprint before draining writers"
    docker compose --project-directory "$DEPLOY_DIR" -f "$candidate/docker-compose.yml" \
      --profile app run --rm --no-deps --entrypoint python migrate \
      migrations/versions/0023_company_registry.py
  fi
  bot_id=$(container_id bot)
  scheduler_id=$(container_id scheduler)
  if [[ -n "$bot_id" || -n "$scheduler_id" ]]; then
    [[ -n "$bot_id" && -n "$scheduler_id" ]] || fail "incomplete live application pair"
    previous=$(docker inspect --format '{{.Config.Image}}' "$bot_id")
    [[ "$previous" =~ ^ghcr\.io/[a-z0-9._/-]+@sha256:[a-f0-9]{64}$ &&
       "$previous" == "$(docker inspect --format '{{.Config.Image}}' "$scheduler_id")" ]] ||
      fail "previous applications must use one immutable digest"
    if [[ -n "$mcp_id" ]]; then
      [[ "$(docker inspect --format '{{.Config.Image}}' "$mcp_id")" == "$previous" ]] || fail "MCP must use the current application digest"
    fi
    mkdir -p releases
    saved=$(mktemp -d "$DEPLOY_DIR/releases/release.XXXXXXXX")
    mkdir "$saved/scripts"
    cp docker-compose.yml "$saved/"
    cp scripts/{deploy-production,backup-database}.sh "$saved/scripts/"
    printf '%s\n' "$previous" > "$saved/image"
    printf '%s\n' "$EXPECTED_VOLUME" > "$saved/volume"
    printf '%s\n' "$schema" > "$saved/schema"
    docker inspect --format '{{.Image}}' "$postgres_id" > "$saved/database-image"
    sha256sum .env > "$saved/config.sha256"
    sed '/^[[:space:]]*NEWS_AGENT_IMAGE[[:space:]]*=/d' .env | sha256sum | cut -d' ' -f1 > "$saved/config-values.sha256"
    printf '%s\n' "${services[*]}" > "$saved/services"
    if [[ -n "$mcp_id" ]]; then sha256sum .env.mcp > "$saved/mcp-config.sha256"; fi
    (
      cd "$saved"
      files=(docker-compose.yml scripts/*.sh image volume schema database-image config*.sha256 services)
      if [[ -f mcp-config.sha256 ]]; then files+=(mcp-config.sha256); fi
      sha256sum "${files[@]}" > manifest
    )
    log "Rollback bundle: ${saved##*/}"
  fi
else
  # The operator has verified compatibility with EXPECTED_SCHEMA. Never run old Alembic.
  docker image inspect "$NEWS_AGENT_IMAGE" >/dev/null || docker pull "$NEWS_AGENT_IMAGE"
fi

check_drained
log "Draining ${services[*]}"
docker compose --profile app --profile research stop --timeout "${DEPLOY_DRAIN_SECONDS:-180}" "${services[@]}"
for service in "${services[@]}"; do
  running=$(container_id "$service")
  [[ -z "$running" ]] || fail "$service still running"
  stopped=$(docker compose --profile app --profile research ps -aq "$service")
  if [[ -n "$stopped" ]]; then
    code=$(docker inspect --format '{{.State.ExitCode}}' "$stopped")
    [[ "$code" != 137 ]] || fail "$service was killed during drain"
  fi
done
check_drained
check_database
[[ "$(sql 'SELECT version_num FROM alembic_version')" == "$schema" ]] || fail "revision changed during drain"

if [[ "$action" == promote ]]; then
  archive=$(env DEPLOY_DIR="$DEPLOY_DIR" bash "$candidate/scripts/backup-database.sh" \
    --release "$schema" "$postgres_id")
  sha256sum -c "$archive.sha256" >/dev/null
  log "VPS backup restored and verified at $archive"
fi

if [[ "$candidate" != "$PWD" ]]; then
  install -m 600 "$candidate/docker-compose.yml" .
  install -m 700 "$candidate"/scripts/{backup-database,deploy-production}.sh scripts/
fi
check_database
if [[ "$action" == promote ]]; then
  log "Migrating once"
  docker compose --profile app --profile research run --rm --no-deps migrate
  heads=$(docker compose --profile app --profile research run --rm --no-deps migrate alembic heads)
  [[ "$heads" == "$(sql 'SELECT version_num FROM alembic_version') (head)" ]] || fail "unexpected schema after migration"

  # Only a verified, drained promotion owns this repair. Age alone cannot prove shutdown.
  if [[ -n "$scheduler_id" ]]; then
    running=$(container_id scheduler)
    [[ -z "$running" ]] || fail "scheduler restarted before trace recovery"
    recovered=$(sql "WITH recovered AS (
    UPDATE runtime_runs AS old
    SET status = 'cancelled', completed_at = now(),
        summary = 'Trace reconciled after scheduler drain. Operation outcome unknown.'
    WHERE old.trigger = 'scheduler' AND old.status = 'running'
      AND old.started_at < now() - interval '24 hours' AND old.completed_at IS NULL
      AND old.workflow IN ('market_alert_assess', 'market_alert_deliver', 'market_alert_collect',
                           'issuer_releases', 'issuer_collection', 'research_projection', 'headline_discovery',
                           'headline_review', 'theme_discovery', 'discovery_capture')
      AND old.telegram_user_id IS NULL AND old.chat_id IS NULL
      AND old.metadata = '{}'::jsonb AND old.summary IS NULL
      AND NOT EXISTS (SELECT FROM runtime_steps WHERE run_id = old.id)
      AND NOT EXISTS (SELECT FROM runtime_alerts WHERE run_id = old.id)
      AND EXISTS (
        SELECT FROM runtime_runs later
        WHERE later.trigger = 'scheduler' AND later.workflow = old.workflow
          AND later.started_at > old.started_at
          AND later.status IN ('completed', 'completed_with_errors', 'failed', 'cancelled')
          AND later.completed_at BETWEEN later.started_at AND now()
      )
    RETURNING old.id
  ) SELECT count(*) FROM recovered")
    [[ "$recovered" =~ ^[0-9]+$ ]] || fail "unexpected scheduler trace recovery result"
    log "Reconciled $recovered abandoned scheduler traces"
  fi
fi

baseline=$(sql 'SELECT COALESCE(MAX(id),0) FROM job_runs')
[[ "$baseline" =~ ^[0-9]+$ ]] || fail "invalid scheduler baseline"
stop_failed_start() {
  docker compose --profile app --profile research stop --timeout "${DEPLOY_DRAIN_SECONDS:-180}" "${services[@]}"
}
trap stop_failed_start EXIT
docker compose --profile app --profile research up -d --no-build --no-deps --pull never --force-recreate "${services[@]}"
sleep "$STARTUP_WAIT_SECONDS"
deadline=$((SECONDS + ${DEPLOY_PROGRESS_TIMEOUT_SECONDS:-480}))
while true; do
  check_database
  for service in "${services[@]}"; do
    assert_running "$service"
    assert_expected_image "$service"
  done
  progress=$(sql "SELECT EXISTS (SELECT 1 FROM job_runs WHERE id > $baseline
    AND job_type IN ('breaking_resources','daily_resources','market_prices')
    AND status IN ('completed','completed_with_errors') AND completed_at IS NOT NULL)")
  [[ "$progress" == t ]] && break
  (( SECONDS < deadline )) || fail "no fresh scheduler progress"
  sleep 5
done
if [[ "${services[*]}" == *research-mcp* ]]; then
  docker compose --profile research exec -T research-mcp python -m news_agent.v2.reads get_market_changes >/dev/null
  docker compose --profile research exec -T research-mcp python -c '
from urllib.request import urlopen
from urllib.error import HTTPError
try:
    urlopen("http://127.0.0.1:8000/mcp", timeout=5)
except HTTPError as error:
    if error.code != 401:
        raise
else:
    raise SystemExit("MCP authentication check failed")
'
fi
updated_env=$(mktemp "$DEPLOY_DIR/.env.XXXXXXXX")
awk '$0 !~ /^[[:space:]]*NEWS_AGENT_IMAGE[[:space:]]*=/' "$ENV_FILE" > "$updated_env"
printf 'NEWS_AGENT_IMAGE=%s\n' "$NEWS_AGENT_IMAGE" >> "$updated_env"
chmod 600 "$updated_env"
mv "$updated_env" "$ENV_FILE"
trap - EXIT
log "$action succeeded: $NEWS_AGENT_IMAGE"
docker compose --profile app --profile research ps
