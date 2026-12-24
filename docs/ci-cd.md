# CI/CD and production deployment

## Continuous integration

`.github/workflows/ci.yml` runs for pull requests, manual dispatches, and direct pushes to
`agent/**` or `codex/**`. A push to `main` does not start duplicate CI; the publishing workflow
calls CI before building an image.

CI runs Ruff on Python 3.12, pytest on Python 3.11 and 3.12, Alembic against PostgreSQL 16 with
pgvector, and a `linux/amd64` container build. The publishing caller skips the preliminary image
build and performs one authoritative build after validation. Protect `main` with the `Ruff`, both
`Tests (Python ...)`, and `Container build` pull-request checks.

## Publishing and manual promotion

`.github/workflows/publish-container.yml` runs for `main`, `v*` tags, and manual dispatches. It
publishes one `linux/amd64` image to GHCR with branch/tag, SHA, and (on `main`) `latest` tags.
Compilation, tests, SBOM generation, and building happen on GitHub-hosted runners.

Merging into `main` **publishes only**. The deploy job is in the separate
[Promote published image](../.github/workflows/promote.yml) workflow and runs only
on an explicit dispatch from `main`. Protect the GitHub `production` environment
with approvals and a main-only branch policy. Only the publish job has package-write access.

Configure these `production` Environment secrets:

- `DEPLOY_HOST`: VPS hostname or address.
- `DEPLOY_PORT`: SSH port, normally `22`.
- Set `DEPLOY_USER` to `prod`, the deployment account with a rootless Docker daemon.
- `DEPLOY_SSH_PRIVATE_KEY`: its dedicated private key.
- `DEPLOY_SSH_KNOWN_HOSTS`: an out-of-band-verified host-key line.

Promotion stages Compose and the deployment scripts in a private candidate folder under `~/news-agent`. Application and
database secrets stay exclusively in `~/news-agent/.env`. The GHCR package must be public, or the
server must already be authenticated using a read-only package token:

```bash
printf '%s' "$GHCR_READ_TOKEN" | docker login ghcr.io -u <github-user> --password-stdin
```

Do not put that token in the project `.env`; Docker stores it in the deployment user's Docker
configuration.

## Server setup

Install [rootless Docker](https://docs.docker.com/engine/security/rootless/) and the Compose
plugin for `prod` on a 64-bit x86 Linux server. Enable lingering for its user service.
Check that a noninteractive SSH login as `prod` runs `docker info` with `name=rootless`
in the security options. The deployment works under `/home/prod/news-agent` and needs
no sudo or system Docker group membership. For a new installation, create a private
environment file as `prod`. On migration, transfer the existing environment securely
and restore a verified PostgreSQL backup into the rootless daemon before starting the app.

```bash
install -d -m 700 ~/news-agent
install -m 600 /dev/null ~/news-agent/.env
editor ~/news-agent/.env
```

At minimum it needs non-empty `TELEGRAM_BOT_TOKEN`, `OPENAI_API_KEY`, and `POSTGRES_PASSWORD`,
plus enabled provider keys:

```dotenv
TELEGRAM_BOT_TOKEN=<secret>
OPENAI_API_KEY=<secret>
POSTGRES_DB=news_agent
POSTGRES_USER=news_agent
POSTGRES_PASSWORD=<output from: openssl rand -hex 32>
```

Use a hexadecimal database password because Compose inserts it into the internal database URL.
`POSTGRES_PASSWORD` initializes the role only when the volume is new; changing the file does not
rotate an existing role.

Do not copy a local-development `.env` to production. The deployment rejects group/world-accessible
`.env` files. It validates Compose, an approximately 4 GB host, 768 MiB currently available
memory, and 10 GiB free disk. Override thresholds only when necessary with
`DEPLOY_MIN_TOTAL_MEMORY_KIB`, `DEPLOY_MIN_AVAILABLE_MEMORY_KIB`, or
`DEPLOY_MIN_FREE_DISK_KIB` in the SSH user's environment.

PostgreSQL has no host port and is reachable only through the internal Docker network. The bot
and scheduler also join Docker's default network for outbound provider and Telegram access.

## Release checklist

Promotion assumes the v1 PostgreSQL service is already healthy and migrated through
`0007_market_alerts` or later. Provision a fresh database separately. Use Linux with
`flock`, GNU coreutils and Compose v2. Back up the previous private configuration
in the operator vault and rehearse a restore to a separate database first.

1. Install an owner-controlled executable at `~/news-agent/verify-offsite-backup`.
   It receives the absolute archive path, checksum file and pre-migration Alembic revision.
   Copy to protected off-host storage and return zero only after verifying the remote
   checksum. Until this hook is configured promotion stops before downtime.
2. Freeze manual refreshes and parallel writers. Pause backfills and any private
   research readers. Inspect pending sends and reservations. Choose a quiet window
   away from scheduled reports. Record the existing project, volume and revision.
   Never log secrets or expanded Compose configuration.
3. In GitHub Actions, run **Promote published image** on `main`. Enter the immutable
   `sha256:…` digest from the successful publish for that commit, the current database
   revision and the exact mounted volume name. The script checks the image's revision
   label, rootless daemon, database identity, environment, resources and host lock.
4. The script saves the previous digest, Compose file, scripts, schema, database image
   ID, volume and a checksum of the private configuration under `releases/release.*`.
   It stops the writers with a 180-second grace period and checks for active jobs,
   uncertain deliveries and killed processes. A new bot or scheduler handles SIGTERM
   by finishing work. The original v1 binaries require manual quiescence first.
5. After the drain, the script verifies the dump in `recovery/` by streaming it through
   `pg_restore`, checks the off-host copy hook and runs one migration. It verifies the
   expected head and recreates only bot and scheduler. PostgreSQL is never pulled or
   recreated. A fresh finished scheduler job and matching running images are required
   within the startup window. Review any completed-with-errors results separately.
6. Reconcile delivery IDs, reports and budgets before resuming paused jobs. Keep the
   rollback bundle, digest and recovery archive for at least 14 days and two successful
   releases. These files are outside normal backup rotation. Retire old candidates
   only after the rollback window. Recheck capacity before every release.

Read-only inventory on the VPS

```bash
cd ~/news-agent
docker compose --profile app ps
docker inspect --format '{{range .Mounts}}{{.Name}} {{.Destination}}{{println}}{{end}}' "$(docker compose ps -q postgres)"
docker compose exec -T postgres sh -ec 'psql -XAt -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT version_num FROM alembic_version"'
```

## Failure and application-only rollback

Preflight failures leave the running services alone. A failed dump, off-host verification
or migration after shutdown leaves writers stopped. Startup failures trigger a stop of
both apps. Confirm their actual state. A failed migration requires an object-level
inspection before any restart. A matching revision string alone is insufficient.

After verifying compatibility on a copy, confirming the saved configuration checksum,
reconciling ambiguous sends and pausing new writers, run the **new controller** from
the staged candidate, even if the active scripts are old. Substitute the logged bundle
ID and the current verified revision. The host lock covers rollback too.

```bash
cd ~/news-agent
EXPECTED_SCHEMA=0007_market_alerts bash .candidate.EXAMPLE/scripts/deploy-production.sh rollback release.EXAMPLE
```

This verifies the manifest and volume, restores the old files and image and requires
new scheduler progress. It never invokes migrations or restores the database. If data
is damaged, preserve the affected volume, restore to a new isolated target and reconcile
later writes before an explicitly approved switch. See the [rollback matrix](../reports/hello-stock-migration.html#rollback).

## Four-gigabyte resource envelope

| Service | Memory limit | PID limit |
| --- | ---: | ---: |
| PostgreSQL | 768 MiB | 200 |
| Bot | 640 MiB | 256 |
| Scheduler | 1024 MiB | 384 |
| One-shot migration | 512 MiB | 128 |

The steady stack is capped at 2432 MiB (2.375 GiB), leaving about 1.625 GiB for Linux, Docker,
SSH, and light services. During deployment, PostgreSQL plus migration is capped at 1280 MiB.
Every service rotates JSON logs at 10 MiB times three files. PostgreSQL uses
`shared_buffers=128MB`, `work_mem=4MB`, `maintenance_work_mem=64MB`, and `max_connections=40`.

Expected usage is 150–350 MiB for PostgreSQL, 180–350 MiB for bot, and 220–400 MiB for an idle
scheduler (450–800 MiB during refresh). The stack should typically use 550 MiB–1.5 GiB and the
whole server 1.3–2.8 GiB. Idle CPU is low and scheduler work can approach one core; 2 vCPU is
adequate. An unpacked runtime image should use about 0.8–1.5 GB. A 120 GB disk is sufficient with
log rotation, 14-day backup retention, and periodic unused-image pruning.

## Monitoring, backup, and restore

```bash
cd ~/news-agent
docker compose --profile app ps
docker compose --profile app logs --tail=200 bot scheduler
docker stats --no-stream
docker inspect --format '{{.Config.Image}}' "$(docker compose --profile app ps -q bot)"
ls -lh backups/
df -h .
```

Backups use PostgreSQL custom format. A partial file is promoted only after a full archive read; completed
backups older than `BACKUP_RETENTION_DAYS` (14 by default) are deleted after a successful new
backup. Copy backups off-host if the data cannot be recreated. The helper can also be scheduled:

```cron
0 3 * * * /home/<deploy-user>/news-agent/scripts/backup-database.sh >> /home/<deploy-user>/news-agent/backup.log 2>&1
```

Rehearse with compatible roles and pgvector in an empty, isolated database.
Use `pg_restore --exit-on-error` against that target. Check row counts, Alembic
revision, delivery checkpoints and budgets. Block outbound network access during the drill.
After promotion verify a successful refresh, inspect the alert queue and compare resource
usage with the rehearsed limits. A live send requires a verified test destination.
