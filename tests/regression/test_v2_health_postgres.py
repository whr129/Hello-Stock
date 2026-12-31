import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.settings import Settings
from news_agent.storage.models import RuntimeRun
from news_agent.v2.health import health_report

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_operator_health_is_read_only_and_redacts_runtime_details(
    sessions, monkeypatch,  # noqa: F811
):
    monkeypatch.setattr("news_agent.v2.health.approved_source", lambda _: None)
    now = datetime.now(UTC)
    async with sessions.begin() as session:
        session.add(
            RuntimeRun(
                workflow="headline_discovery",
                trigger="scheduler",
                status="failed",
                started_at=now,
                summary="PRIVATE_TRANSCRIPT_SENTINEL",
                chat_id=1234567,
                telegram_user_id=1234567,
            )
        )
    settings = Settings(_env_file=None, DATABASE_URL=URL, DAILY_RESEARCH_REPORT_ENABLED=False)
    first = await health_report(sessions, settings, now=now)
    second = await health_report(sessions, settings, now=now)
    assert first == second
    assert first["scheduler_24h"]["failed"] >= 1
    assert first["flags"]["daily_research_report_enabled"] is False
    assert first["flags"]["market_alert_strict_sources"] is True
    assert first["flags"]["market_price_pipeline_interval_seconds"] == 0
    assert first["quality_evaluation"] == "not_checked"
    assert "company_feed_unavailable" in first["gaps"]
    assert "active_roster_missing" not in first["gaps"]
    assert "completed_projection_missing_or_stale" not in first["gaps"]
    assert "roster" not in first and "projections" not in first
    monkeypatch.setattr(
        "news_agent.v2.health.feed_health",
        lambda *_: {"issuer_release": {"approved": 8, "fresh": 8, "errors": 0}},
    )
    partial = await health_report(sessions, settings, now=now)
    assert "company_feed_partial" in partial["gaps"]
    serialized = json.dumps(first, default=str)
    assert "PRIVATE_TRANSCRIPT_SENTINEL" not in serialized
    assert "1234567" not in serialized
    assert "database_url" not in serialized


async def test_health_distinguishes_historical_traces_without_inferring_process_state(
    sessions,  # noqa: F811
):
    now = datetime(1999, 4, 1, tzinfo=UTC)
    prefix = uuid4().hex
    runs = [
        RuntimeRun(workflow=prefix + "-recovered", trigger="scheduler", status="running",
                   started_at=now - timedelta(days=3)),
        RuntimeRun(workflow=prefix + "-recovered", trigger="scheduler", status="completed",
                   started_at=now - timedelta(hours=1), completed_at=now),
        RuntimeRun(workflow=prefix + "-unknown", trigger="scheduler", status="running",
                   started_at=now - timedelta(days=2)),
        # A future terminal row cannot explain the state at this cutoff.
        RuntimeRun(workflow=prefix + "-unknown", trigger="scheduler", status="completed",
                   started_at=now + timedelta(hours=1), completed_at=now + timedelta(hours=2)),
        RuntimeRun(workflow=prefix + "-recent", trigger="scheduler", status="running",
                   started_at=now - timedelta(minutes=20)),
    ]
    try:
        async with sessions.begin() as session:
            session.add_all(runs)
        report = await health_report(sessions, Settings(_env_file=None, DATABASE_URL=URL), now=now)
        assert report["scheduler_trace_diagnostics"] == {
            "historical_running": 2,
            "historical_running_with_later_finished_run": 1,
            "historical_running_without_later_finished_run": 1,
            "recent_running_over_15_minutes": 1,
            "process_state": "not_checked",
        }
        assert report["scheduler_current"]["running_over_15_minutes"] == 3
        assert report["scheduler_24h"]["running_over_15_minutes"] == 1
        assert "scheduler_errors_or_long_running_work" in report["gaps"]
        assert prefix not in json.dumps(report, default=str)
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(RuntimeRun).where(
                RuntimeRun.id.in_([run.id for run in runs if run.id is not None])
            ))
