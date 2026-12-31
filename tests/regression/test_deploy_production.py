import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "ghcr.io/example/news-agent@sha256:" + "a" * 64
PREVIOUS = "ghcr.io/example/news-agent@sha256:" + "b" * 64

DOCKER = r"""#!/usr/bin/env bash
set -eu
printf '%s\n' "$*" >> "$HOME/commands"
mode=${MODE:-}
case "$*" in
  'info '*) echo '["name=rootless"]';;
  'image inspect --format '*) echo "$RELEASE_SHA";;
  *' ps -q '*)
    service=${*: -1}
    if [[ $service == research-mcp && ! -f $HOME/mcp ]]; then exit 0; fi
    if [[ $service == postgres || -f $HOME/active ]]; then echo "$service-id"; fi;;
  *' ps -aq '*) echo stopped;;
  *' config --services') printf 'bot\nscheduler\nresearch-mcp\n';;
  *'.Config.Image'*)
    if [[ -f "$HOME/started" ]]; then echo "$NEWS_AGENT_IMAGE"; else echo "$PREVIOUS"; fi;;
  *'.State.Health'*) echo healthy;;
  *'.State.ExitCode'*) echo 0;;
  *'.State.Status'*)
    if [[ $mode == startup && $* == *scheduler-id ||
          $mode == mcp-startup && $* == *research-mcp-id ]]; then
      echo exited
    else
      echo running
    fi;;
  *'.Mounts'*) echo prod-data;;
  *'{{.Image}}'*) echo postgres-image-id;;
  *'pg_database_size'*)
    if [[ $mode == restore_space ]]; then echo 999999999999; else echo 8; fi;;
  *' stop --timeout '*) rm -f "$HOME/active";;
  *'pg_dump '*) echo testdump;;
  'run --rm -i --network none '*)
    grep -q testdump || exit 4
    [[ $* == *postgres-image-id* && $* == *pg_restore* && $* == *alembic_version* ]]
    if [[ $mode == restore ]]; then exit 23; fi
    if [[ $mode == corrupt ]]; then
      printf 'corrupt' >> "$HOME"/news-agent/recovery/.dump.????????
    fi
    if [[ $mode == wrong_restore ]]; then echo stale; else echo "${FAKE_SCHEMA:-0007}"; fi;;
  *'pg_restore '*)
    grep -q testdump || exit 4
    if [[ $mode == backup ]]; then exit 23; fi;;
  *'SELECT version_num'*) echo "${FAKE_SCHEMA:-0007}";;
  *'UPDATE runtime_runs'*)
    printf '%s' "${*: -1}" > "$HOME/reconcile.sql"
    if [[ $mode == trace_repair ]]; then exit 23; fi
    echo 0;;
  *'SELECT COALESCE(MAX(id)'*) echo 12;;
  *'id > 12'*)
    if [[ $mode == stalled ]]; then echo f; else echo t; fi;;
  *'market_alert_deliveries'*)
    if [[ $mode == busy ]]; then echo t; else echo f; fi;;
  *'migrate alembic heads') echo "${FAKE_SCHEMA:-0007} (head)";;
  *'0011_schema_integrity.py')
    if [[ $mode == missing_values ]]; then exit 43; fi;;
  *'0023_company_registry.py')
    if [[ $mode == ambiguous_company ]]; then exit 44; fi;;
  *'run --rm --no-deps migrate')
    if [[ $mode == migration ]]; then exit 42; fi;;
  *' up -d '*)
    touch "$HOME/active" "$HOME/started"
    echo "$NEWS_AGENT_IMAGE" > "$HOME/image";;
esac
"""


@pytest.fixture
def deployment(tmp_path: Path, monkeypatch):
    root = tmp_path / "news-agent"
    root.mkdir()
    for directory in (root, tmp_path / "candidate"):
        (directory / "scripts").mkdir(parents=True)
        (directory / "docker-compose.yml").write_text(directory.name)
        for script in ("backup-database.sh", "deploy-production.sh"):
            shutil.copy(ROOT / "scripts" / script, directory / "scripts")
    env = root / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=x\nOPENAI_API_KEY=x\nPOSTGRES_PASSWORD=x\n")
    env.chmod(0o600)
    for path, script in [
        (tmp_path / "docker", DOCKER),
        (tmp_path / "flock", '#!/bin/sh\n[ "$MODE" != lock ]\n'),
    ]:
        path.write_text(script)
        path.chmod(0o700)
    for key, value in {
        "HOME": str(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "NEWS_AGENT_IMAGE": IMAGE, "PREVIOUS": PREVIOUS,
        "EXPECTED_VOLUME": "prod-data", "EXPECTED_SCHEMA": "0007", "RELEASE_SHA": "a" * 40,
        "DEPLOY_MIN_TOTAL_MEMORY_KIB": "0", "DEPLOY_MIN_AVAILABLE_MEMORY_KIB": "0",
        "DEPLOY_MIN_FREE_DISK_KIB": "0", "DEPLOY_STARTUP_WAIT_SECONDS": "0",
        "DEPLOY_PROGRESS_TIMEOUT_SECONDS": "0",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("DEPLOY_DIR", raising=False)
    (tmp_path / "active").touch()
    return tmp_path


def run(path, *args, mode=""):
    return subprocess.run(
        ["bash", str(path / "candidate/scripts/deploy-production.sh"), *(args or ["promote"])],
        env={**os.environ, "MODE": mode}, cwd=path, capture_output=True, text=True,
    )


def test_routine_and_release_backups_rotate_only_verified_local_files(deployment):
    root = deployment / "news-agent"
    daily = root / "backups"
    release = root / "recovery"
    for folder in (daily, release):
        folder.mkdir()
        for age in (8, 15):
            for suffix in (".dump", ".dump.sha256"):
                path = folder / f"news_agent_{age}{suffix}"
                path.write_text("old")
                stamp = time.time() - age * 86400
                os.utime(path, (stamp, stamp))

    assert run(deployment, mode="restore").returncode
    assert (release / "news_agent_15.dump").exists()
    assert run(deployment).returncode == 0
    assert (release / "news_agent_8.dump").exists()
    assert not list(release.glob("news_agent_15.*"))
    assert (daily / "news_agent_15.dump").exists()

    result = subprocess.run(
        ["bash", str(root / "scripts/backup-database.sh")],
        text=True, capture_output=True, check=True,
    )
    archive = Path(result.stdout.strip())
    assert list(daily.glob("*.dump")) == [archive]
    assert list(daily.glob("*.sha256")) == [Path(f"{archive}.sha256")]


def test_drains_before_verified_backup_and_can_resume_old_image(deployment):
    path = deployment
    result = run(path)
    assert result.returncode == 0, result.stderr
    assert "readonly variable" not in result.stderr
    calls = path / "commands"
    log = calls.read_text()
    assert log.index("0011_schema_integrity.py") < log.index("stop --timeout")
    assert log.index("stop --timeout") < log.index("pg_dump") < log.index("pg_restore")
    restore = log.index("run --rm -i --network none")
    assert log.index("pg_restore") < restore < log.index("run --rm --no-deps migrate")
    assert log.index("run --rm --no-deps migrate") < log.index("UPDATE runtime_runs")
    assert log.index("UPDATE runtime_runs") < log.index(" up -d ")
    assert "pull postgres" not in log and "up -d --no-build postgres" not in log
    assert (path / "image").read_text().strip() == IMAGE
    root = path / "news-agent"
    archive, = (root / "recovery").glob("*.dump")
    assert archive.stat().st_mode & 0o777 == 0o600
    assert archive.parent.stat().st_mode & 0o777 == 0o700
    subprocess.run(["sha256sum", "-c", f"{archive}.sha256"], check=True, cwd=archive.parent)
    bundle, = (root / "releases").glob("release.*")
    assert not (bundle / ".env").exists()
    calls.write_text("")
    result = run(path, "rollback", bundle.name)
    assert result.returncode == 0, result.stderr
    assert " migrate" not in calls.read_text() and "pg_dump" not in calls.read_text()
    assert "UPDATE runtime_runs" not in calls.read_text()
    assert (root / "docker-compose.yml").read_text() == "news-agent"
    assert (path / "image").read_text().strip() == PREVIOUS


@pytest.mark.parametrize(
    "mode", ["lock", "busy", "volume", "schema", "disk", "restore_space", "env", "missing_values"]
)
def test_preflight_failure_leaves_writers_alone(deployment, monkeypatch, mode):
    if mode == "env":
        (deployment / "news-agent/.env").unlink()
    if mode == "disk":
        monkeypatch.setenv("DEPLOY_MIN_FREE_DISK_KIB", "999999999999")
    if mode in {"schema", "volume"}:
        monkeypatch.setenv("EXPECTED_" + mode.upper(), "wrong")
    assert run(deployment, mode=mode).returncode
    assert (deployment / "active").exists()


@pytest.mark.parametrize(
    "mode", ["backup", "restore", "corrupt", "wrong_restore", "migration",
             "trace_repair", "startup", "stalled"]
)
def test_failed_cutover_stops_at_the_failed_stage(deployment, mode):
    result = run(deployment, mode=mode)
    assert result.returncode
    log = (deployment / "commands").read_text()
    assert not (deployment / "active").exists()
    assert ("run --rm --no-deps migrate" in log) == (
        mode in {"migration", "trace_repair", "startup", "stalled"}
    )
    assert ("UPDATE runtime_runs" in log) == (mode in {"trace_repair", "startup", "stalled"})
    assert (" up -d " in log) == (mode in {"startup", "stalled"})
    if mode in {"backup", "restore", "corrupt", "wrong_restore"}:
        assert not list((deployment / "news-agent/recovery").iterdir())
    if mode == "migration":
        assert result.returncode == 42


def test_bootstrap_requires_prepared_database_without_a_previous_pair(deployment):
    (deployment / "active").unlink()
    result = run(deployment)
    assert result.returncode == 0, result.stderr
    assert not (deployment / "news-agent/releases").exists()


def test_active_mcp_is_promoted_checked_and_rolled_back(deployment):
    (deployment / "mcp").touch()
    (deployment / "news-agent/.env.mcp").write_text("V2_MCP_TOKEN=test-token\n")
    result = run(deployment)
    assert result.returncode == 0, result.stderr
    calls = (deployment / "commands").read_text()
    assert "--force-recreate bot scheduler research-mcp" in calls
    assert "--timeout 180 bot scheduler research-mcp" in calls
    assert "news_agent.v2.reads get_market_changes" in calls
    root = deployment / "news-agent"
    assert f"NEWS_AGENT_IMAGE={IMAGE}\n" in (root / ".env").read_text()
    bundle, = (root / "releases").glob("release.*")
    assert (bundle / "services").read_text().strip() == "bot scheduler research-mcp"
    result = run(deployment, "rollback", bundle.name)
    assert result.returncode == 0, result.stderr
    assert f"NEWS_AGENT_IMAGE={PREVIOUS}\n" in (root / ".env").read_text()


def test_rollback_rejects_changed_private_settings(deployment):
    assert run(deployment).returncode == 0
    root = deployment / "news-agent"
    bundle, = (root / "releases").glob("release.*")
    with (root / ".env").open("a") as handle:
        handle.write("CHANGED_POLICY=true\n")
    assert run(deployment, "rollback", bundle.name).returncode != 0
    assert (deployment / "active").exists()


def test_failed_mcp_start_stops_the_full_release(deployment, monkeypatch):
    (deployment / "mcp").touch()
    (deployment / "news-agent/.env.mcp").write_text("V2_MCP_TOKEN=test-token\n")
    result = run(deployment, mode="mcp-startup")
    assert result.returncode != 0
    assert not (deployment / "active").exists()
    assert "NEWS_AGENT_IMAGE=" not in (deployment / "news-agent/.env").read_text()
    bundle, = (deployment / "news-agent/releases").glob("release.*")
    monkeypatch.delenv("NEWS_AGENT_IMAGE")
    result = run(deployment, "rollback", bundle.name)
    assert result.returncode == 0, result.stderr
    assert (deployment / "image").read_text().strip() == PREVIOUS
    assert (deployment / "commands").read_text().count(
        "--force-recreate bot scheduler research-mcp"
    ) == 2


def test_registry_conflict_stops_promotion_before_drain(deployment, monkeypatch):
    for name in ("FAKE_SCHEMA", "EXPECTED_SCHEMA"):
        monkeypatch.setenv(name, "0022_retire_focused_roster")
    assert run(deployment, mode="ambiguous_company").returncode != 0
    commands = (deployment / "commands").read_text()
    assert "0023_company_registry.py" in commands
    assert "stop --timeout" not in commands


def test_repeat_promotion_after_alignment_skips_old_index_checks(deployment, monkeypatch):
    monkeypatch.setenv("EXPECTED_SCHEMA", "0011_schema_integrity")
    monkeypatch.setenv("FAKE_SCHEMA", "0011_schema_integrity")
    result = run(deployment)
    assert result.returncode == 0, result.stderr
    assert "0011_schema_integrity.py" not in (deployment / "commands").read_text()


@pytest.mark.skipif(not os.getenv("NEWS_AGENT_TEST_DATABASE_URL"), reason="PostgreSQL required")
def test_drained_repair_only_closes_superseded_periodic_traces(deployment):
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from test_alert_storage_postgres import safe_url

    result = run(deployment)
    assert result.returncode == 0, result.stderr
    repair = text((deployment / "reconcile.sql").read_text())
    engine = create_engine(make_url(safe_url()).set(drivername="postgresql+psycopg"))
    try:
        with engine.connect() as conn:
            for table in ("runtime_runs", "runtime_steps", "runtime_alerts", "runtime_errors"):
                conn.execute(text(
                    f"CREATE TEMP TABLE {table} AS SELECT * FROM public.{table} LIMIT 0"
                ))
            conn.execute(text("""
                INSERT INTO runtime_runs (id, workflow, trigger, status, metadata, started_at)
                SELECT n, 'market_alert_deliver', 'scheduler', 'running', '{}'::jsonb,
                       now() - interval '2 days'
                FROM generate_series(1, 13) AS n
            """))
            for statement in (
                "UPDATE runtime_runs SET trigger='manual' WHERE id=2",
                "UPDATE runtime_runs SET chat_id=1 WHERE id=3",
                "UPDATE runtime_runs SET telegram_user_id=1 WHERE id=4",
                "UPDATE runtime_runs SET metadata=jsonb_build_object('key',1) WHERE id=5",
                "UPDATE runtime_runs SET workflow='daily_research_report' WHERE id=6",
                "UPDATE runtime_runs SET started_at=now()-interval '1 hour' WHERE id=7",
                "UPDATE runtime_runs SET workflow='market_alert_collect' WHERE id=8",
                "UPDATE runtime_runs SET summary='existing' WHERE id=9",
                "INSERT INTO runtime_steps (run_id) VALUES (10)",
                "INSERT INTO runtime_alerts (run_id) VALUES (11)",
                "UPDATE runtime_runs SET completed_at=now() WHERE id=12",
                "INSERT INTO runtime_errors (run_id) VALUES (1)",
            ):
                conn.execute(text(statement))
            assert conn.scalar(repair) == 0
            conn.execute(text("""
                UPDATE runtime_runs SET started_at=now()-interval '1 minute',
                  status='completed', completed_at=now() WHERE id=13
            """))
            assert conn.scalar(repair) == 1
            assert conn.scalar(repair) == 0
            assert conn.execute(text("""
                SELECT id FROM runtime_runs WHERE status='cancelled' AND completed_at=now()
                  AND summary LIKE '%outcome unknown%'
            """)).scalars().all() == [1]
            assert conn.scalar(text("SELECT count(*) FROM runtime_errors WHERE run_id=1")) == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize("schema", ["0010_source_articles", "0011_schema_integrity"])
def test_rollback_rejects_writer_from_before_source_migration(deployment, monkeypatch, schema):
    assert run(deployment).returncode == 0
    bundle, = (deployment / "news-agent/releases").glob("release.*")
    monkeypatch.setenv("EXPECTED_SCHEMA", schema)
    monkeypatch.setenv("FAKE_SCHEMA", schema)
    result = run(deployment, "rollback", bundle.name)
    assert result.returncode and "same schema" in result.stderr
    assert (deployment / "active").exists()
