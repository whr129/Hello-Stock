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
| Recovery | Verified off-host copy and a tested restore procedure |
| Host | Rootless Docker, Compose v2, `flock`, GNU coreutils and OpenSSL with CMS support |

The application `.env` requires `TELEGRAM_BOT_TOKEN`, `OPENAI_API_KEY` and
`POSTGRES_PASSWORD`, plus credentials for enabled providers. Keep deployment and
MCP secrets outside Git.

GitHub's `production` environment supplies `DEPLOY_HOST`, `DEPLOY_PORT`,
`DEPLOY_USER`, `DEPLOY_SSH_PRIVATE_KEY` and `DEPLOY_SSH_KNOWN_HOSTS`.
`DEPLOY_USER` must be `prod`. Verify the SSH host key independently. Private GHCR
packages require an existing read-only registry login on the VPS.

## Encrypted backup handoff

The VPS hook encrypts each final database dump with the public recipient
certificate. The Mac receiver downloads ciphertext over SSH, decrypts it into a
streamed checksum in memory, flushes the encrypted file and receipt to disk, then
acknowledges the transfer. The private decryption key stays on the Mac. The dump
contains PostgreSQL data, including private Telegram and memory records.

Configure local path variables `BACKUP_CERTIFICATE`, `BACKUP_KEY` and
`BACKUP_DESTINATION` for the existing certificate, private key and backup folder.
The destination must be private, and the key must exclude access by other users.
Install the hook from the repository on the Mac.

```bash
scp scripts/verify-offsite-backup.sh prod1:news-agent/verify-offsite-backup
scp "$BACKUP_CERTIFICATE" prod1:news-agent/backup-recipient.crt
ssh prod1 'chmod 700 ~/news-agent/verify-offsite-backup; chmod 600 ~/news-agent/backup-recipient.crt'
```

Start the receiver on the Mac before dispatching promotion. Keep this process
running through the final backup step.

```bash
python3 scripts/receive-offsite-backup.py \
  --host prod1 \
  --destination "$BACKUP_DESTINATION" \
  --key "$BACKUP_KEY" \
  --certificate "$BACKUP_CERTIFICATE" \
  --openssl /opt/homebrew/bin/openssl
```

The receiver waits up to 600 seconds for a request. The VPS waits up to 300
seconds for acknowledgment. Each SSH operation has a 120-second timeout, and the
receiver accepts dumps up to 2 GiB. The Mac must be awake and reachable through
its configured SSH connection. A lost acknowledgment can be retried against the
same pending request using the already verified encrypted file. Expired requests
require a new promotion attempt. Inspect an incomplete `.partial` file before
retrying it.

Verification establishes transfer integrity. A separate isolated database restore
establishes recoverability. The local VPS dump remains a private, unencrypted
file. Keep the certificate and key recoverable independently of the VPS.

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
3. Dump the database, read the archive with `pg_restore`, verify its checksum and
   wait for the encrypted off-host acknowledgment.
4. Run migrations once and check the resulting schema head.
5. Recreate the active application services. Require matching running images and
   a completed scheduler job. For MCP, check its database read and rejection of
   an unauthenticated HTTP request.
6. Persist the selected digest atomically as `NEWS_AGENT_IMAGE` in `.env`, so a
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
and verify the off-host backup. Build the index during the normal writer pause.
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

### Backup retention

`backup-database.sh` writes a PostgreSQL custom-format dump and validates every
archive block before completing the file. Its raw-dump retention defaults to
14 days through `BACKUP_RETENTION_DAYS`. Running this helper alone does not copy
the backup off-host. Encrypted transfer directories and Mac copies have no
automatic retention policy. Review their disk usage separately.

Rehearse restores with compatible roles and pgvector in an isolated database with
outbound access blocked. Check schema, counts, reports, delivery checkpoints and
budgets. Preserve the tested recovery key and verify restoration periodically.
