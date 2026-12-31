# Deployment and recovery

[Architecture and release flow](../reports/hello-stock-architecture.html#release) ·
[MCP access](v2-mcp.md) · [V1 archive](v1-archive.md)

## Release contract

CI runs Ruff and the test suite on Python 3.12, checks PostgreSQL migrations
and builds the container.
Merging `main` publishes an immutable `linux/amd64` image to GHCR. Production
promotion is a separate manual workflow on `main`.

The VPS runs rootless Docker as `prod` in `~/news-agent`. PostgreSQL retains its
container and volume during application releases. The bot, scheduler and any
already-running MCP service deploy together at one image digest. An inactive MCP
service stays inactive.

| Input | Requirement |
| --- | --- |
| Published digest | Successful image publication for the selected `main` commit |
| Database schema and volume | Read from the live VPS before promotion |
| Application secrets | Private `.env`, mode `0600` |
| MCP secrets | Separate private `.env.mcp` for the active service |
| Recovery | Verified VPS dump and a successful isolated restore before migration |
| Host | Rootless Docker, Compose v2, `flock`, GNU coreutils and space for a temporary PostgreSQL restore |

The application `.env` requires `TELEGRAM_BOT_TOKEN`, `OPENAI_API_KEY` and
`POSTGRES_PASSWORD`, plus credentials for enabled providers. Keep deployment and
MCP secrets outside Git.

GitHub's `production` environment supplies `DEPLOY_HOST`, `DEPLOY_PORT`,
`DEPLOY_USER`, `DEPLOY_SSH_PRIVATE_KEY` and `DEPLOY_SSH_KNOWN_HOSTS`.
`DEPLOY_USER` must be `prod`. Verify the SSH host key independently. Private GHCR
packages require an existing read-only registry login on the VPS.

## VPS-only backups

The promotion workflow runs entirely on the VPS after GitHub Actions stages
the release over SSH. It needs no Mac receiver, certificate or external storage.
The previous transfer hook and any existing copies are left untouched.

| Location under `~/news-agent` | When created | Default retention |
| --- | --- | --- |
| `recovery/` | Each promotion, after stopping writers | 14 days |
| `backups/` | Each standalone run of `scripts/backup-database.sh` | 7 days |

Both directories are private (0700). Dumps and SHA-256 files use 0600.
The dumps contain private Telegram and memory data and are **unencrypted on
the VPS**. They sit outside the PostgreSQL volume. Losing the VPS, disk or
account can destroy every new backup. This policy covers migration recovery
on a surviving host. Independent disaster recovery is deferred.

Before pausing writers the controller requires its normal disk reserve plus
twice the current database size for the dump and restore. Check Docker's
storage separately if it uses another filesystem. The restore uses the
running PostgreSQL image in a disposable container with fresh storage, a
512 MiB memory limit, no production mounts and no external network. It skips
ownership and grants. Rehearse role and permission recovery separately.

## Promote

Read the service state, schema and mounted volume on the VPS.

```bash
cd ~/news-agent
docker compose --profile app --profile research ps
docker inspect --format '{{range .Mounts}}{{.Name}} {{.Destination}}{{println}}{{end}}' "$(docker compose ps -q postgres)"
docker compose exec -T postgres sh -ec 'psql -XAt -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT version_num FROM alembic_version"'
```

Run **Promote published image** on `main` with the verified digest, schema and
volume. Freeze manual refreshes and backfills during this operation. Reconcile
unfinished jobs, assessments and uncertain sends before restarting writers.

1. Validate the image revision, rootless daemon, private configuration, resources
   and exclusive host lock. Run the 0011 read-only preflight on older revisions
   before stopping any writer. Save the previous image, configuration fingerprints,
   Compose file, scripts and active service set in `releases/release.*`.
2. Drain the active application services with a 180-second timeout. Check that
   writers stopped cleanly and PostgreSQL retained its identity.
3. Dump the database and read every archive block. Restore into the disposable
   container and match the restored Alembic revision to the pre-migration
   revision. Recheck SHA-256 before migration. Any failure blocks migration.
4. Run migrations once and check the resulting schema head.
5. If the release stopped a running scheduler, verify it is still stopped.
   Reconcile only open periodic traces older than 24 hours with a later finished
   run of the same workflow. Exclude user-linked, annotated and child-step or
   alert-linked runs. Keep error records. The trace status becomes `cancelled`
   and its completion time records the repair time. The operation outcome remains
   unknown. No alert, delivery, memory job or report is retried or changed.
   This assumes the VPS is the sole scheduler. Never use age or a later run
   alone to recover a live worker. Rollback skips this step.
6. Recreate the active application services. Require matching running images and
   a completed scheduler job. For MCP, check its database read and rejection of
   an unauthenticated HTTP request.
7. Persist the selected digest atomically as `NEWS_AGENT_IMAGE` in `.env`, so a
   later Compose restart uses the same image.

A scheduler result marked `completed_with_errors` satisfies process progress but
still requires a source-health review. Deployment success does not validate the
roster, research quality or report delivery policy.

## Failure and application-only rollback

**Migration 0010 changes the article writer.** Prepare PostgreSQL 15+ with pgvector,
a verified backup, a maintenance window for the unique index rebuild, and
`TELEGRAM_OWNER_USER_ID` before promotion. Stop every old writer before migrating.
Existing rows stay in place but require a fresh source poll to reestablish provenance.
The controller requires a rollback bundle saved on the **same schema revision**.
Writers from before 0010 assume a globally unique URL.
Roll forward with compatible code or reconcile a verified isolated restore. A schema
downgrade fails atomically when an article URL belongs to multiple sources.

**Migration 0024 separates Census indicators sharing one URL.** Pause all writers
and verify the database backup before rebuilding article uniqueness. Existing IDs and
references stay intact. Census rows without a usable indicator ID remain historical
and lose verified status. Verify the next successful poll and replay it to check for
revision churn. Once indicators share a stored URL, downgrade to 0023 fails safely.
Use a compatible application build or restore the verified pre-migration backup.

**Migration 0011 aligns the schema with the Python models.** Plan a maintenance
window for PostgreSQL to lock and scan 13 tables. From a checkout of the candidate
release against a database at 0010, the following standalone check is read-only.

```bash
PYTHONPATH=src python migrations/versions/0011_schema_integrity.py
```

The check counts missing values across 15 timestamps and three embedding parent
IDs. It also verifies that the memory public ID has both a unique constraint and
a standalone unique index. If the check fails, inspect a verified backup and
recover missing facts from authoritative records before retrying. Do not assign
the current time, guess parents or delete historical rows. The online migration
repeats these checks after draining writers, enforces required values and drops
only the duplicate index. Optional publication dates remain nullable. Downgrading
0011 alone restores the index and previous nullability. Run `alembic check` on
the migrated database to check for differences from the application models.

Preflight failures leave running services unchanged. A failure after the drain
leaves application services stopped. Startup failures stop the attempted release,
including MCP when it was active. Inspect the failed stage before retrying.

Use the current deployment controller to roll back to a saved compatible bundle.
Set `RELEASE_BUNDLE` to its directory name and `EXPECTED_SCHEMA` to the verified
live revision.

```bash
cd ~/news-agent
export EXPECTED_SCHEMA
bash scripts/deploy-production.sh rollback "$RELEASE_BUNDLE"
```

The controller checks the
bundle manifest, database volume, active service set and matching configuration
fingerprints. The digest line can change without invalidating the remaining
configuration fingerprint. MCP configuration must also match when present.
Rollback restores application files and the saved digest, then requires fresh
scheduler progress. It does not downgrade or restore PostgreSQL.

A damaged database requires an isolated restore and reconciliation of later
writes and Telegram delivery checkpoints before switching to the recovered data.
Retire superseded bundles only after deciding their recovery value.

## Capacity and operations

| Service | Memory cap | PID cap |
| --- | ---: | ---: |
| PostgreSQL | 768 MiB | 200 |
| Bot | 640 MiB | 256 |
| Scheduler | 1024 MiB | 384 |
| MCP | 384 MiB | 96 |
| Migration | 512 MiB | 128 |

The active services total 2816 MiB in configured memory caps. Leave capacity for
the operating system and Docker. The controller checks approximately 4 GB total
RAM, 768 MiB available RAM and 10 GiB free disk. PostgreSQL permits 40 connections.
Logs rotate at 10 MiB across three files per service.

```bash
cd ~/news-agent
docker compose --profile app --profile research ps
docker stats --no-stream
docker compose exec -T scheduler python -m news_agent.v2.health
df -h .
```

### Routine poll retention

Before upgrading to `0012_poll_retention`, run the [read-only count](../scripts/audit-retention.sql)
and verify the VPS backup. Build the index during the normal writer pause.
The migration creates the index and an empty aggregate table. The scheduler
starts compaction on its next cleanup tick after restart.

| Setting | Default | Effect |
| --- | ---: | --- |
| `RUNTIME_POLL_RETENTION_DAYS` | 7 | Minimum detail age for completed, unlinked poll counters |
| `RUNTIME_POLL_ROLLUP_DAYS` | 90 | UTC hourly totals counted from completion, at least the detail window |
| `RUNTIME_POLL_CLEANUP_BATCH` | 5,000 | Maximum rows per cleanup tick, between 1 and 50,000 |
| `RUNTIME_RETENTION_DAYS` | 30 | Existing general trace policy and unresolved-delivery exceptions |

Only zero-delivery summaries and evidence-only assessment counters qualify.
Chat identifiers, metadata, linked steps, errors, alerts, actions and unknown
formats exclude a run from early compaction. Each batch updates totals and
removes the corresponding detail in one transaction. An overlapping cleaner
skips that batch. Check `runtime_poll_hours` by workflow and hour, compare
the audit counts before and after cleanup and monitor the 24-hour scheduler
health query. Evidence counts sum poll observations and can count repeated items.

**Recovery limit.** Downgrading drops the aggregate table. Reconstructing
compacted details requires a verified pre-cleanup backup. This policy leaves
research evidence, conversation settings and backup rotation unchanged.

### Routine backups and retention

Run `bash scripts/backup-database.sh` as the deployment user from the
deployment directory. The helper reads every archive block and verifies the
checksum. The full isolated restore also runs for pre-migration backups.

For daily backups, configure one timer on the VPS. A cron entry for the
deployment user can share the deployment lock and wait up to 20 minutes.
Use the same rootless Docker environment as the production workflow.

```cron
15 3 * * * cd "$HOME/news-agent" && flock -w 1200 .release.lock bash scripts/backup-database.sh
```

The helper itself installs no timer. Each successful run removes expired
dumps and checksums from its own directory. `BACKUP_RETENTION_DAYS` overrides
the retention for that invocation. Monitor the age of the newest verified
copy and disk usage. Preserve any files needed for an incident separately.

For recovery, stop writers, run `sha256sum -c "$archive.sha256"` against the
chosen dump and restore to a separate database with matching roles and
pgvector. Check schema, counts, reports, delivery checkpoints and budgets
before switching. Keep the original volume intact until reconciliation.
