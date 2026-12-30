import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.settings import Settings
from news_agent.storage.models import RuntimeRun, Source
from news_agent.storage.repositories import RuntimeRunRepository
from news_agent.v2.health import health_report
from news_agent.v2.models import MarketObservation

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_periodic_trace_finish_preserves_first_commit(sessions):  # noqa: F811
    async with sessions() as session:
        repo = RuntimeRunRepository(session)
        run = await repo.start(workflow="market_alert_deliver", trigger="scheduler")
        await repo.finish(run.id, status="completed", summary="1")
        await session.refresh(run)
        finished_at = run.completed_at
        assert finished_at is not None
        await repo.finish(run.id, status="cancelled", summary="late cleanup")
        await session.refresh(run)
        assert (run.status, run.summary, run.completed_at) == ("completed", "1", finished_at)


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


async def test_health_separates_recovered_polls_from_current_job_errors(sessions):  # noqa: F811
    now = datetime(2001, 1, 1, tzinfo=UTC)
    runs = [
        RuntimeRun(
            workflow="market_alert_collect", trigger="scheduler",
            status="completed_with_errors", started_at=now - timedelta(minutes=3),
            completed_at=now - timedelta(minutes=2, seconds=50),
            summary="{'sources': 30, 'failed': 2}",
        ),
        RuntimeRun(
            workflow="market_alert_collect", trigger="scheduler", status="completed",
            started_at=now - timedelta(minutes=2),
            completed_at=now - timedelta(minutes=1, seconds=50),
            summary="{'sources': 30, 'failed': 0}",
        ),
        RuntimeRun(
            workflow="market_alert_collect", trigger="scheduler", status="completed",
            started_at=now - timedelta(minutes=1), completed_at=now - timedelta(seconds=50),
            summary="{'sources': 0, 'failed': 0}",
        ),
    ]
    settings = Settings(_env_file=None, DATABASE_URL=URL)
    try:
        async with sessions.begin() as session:
            session.add_all(runs)
        report = await health_report(sessions, settings, now=now)
        assert report["scheduler_24h"]["partial"] == 1
        assert "scheduler_errors_24h" in report["history_warnings"]
        assert "scheduler_errors_or_long_running_work" not in report["gaps"]
        assert report["fast_collection_24h"] == {
            "cycles": 3, "cycles_with_sources": 2, "cycles_missing_attempt_counts": 0,
            "partial_cycles": 1, "reported_source_attempts": 60,
            "reported_source_failures": 2,
            "last_successful_poll": runs[1].completed_at,
        }
        runs.append(RuntimeRun(
            workflow="headline_discovery", trigger="scheduler", status="failed",
            started_at=now, completed_at=now, summary="PRIVATE_ERROR",
        ))
        async with sessions.begin() as session:
            session.add(runs[-1])
        report = await health_report(sessions, settings, now=now)
        assert report["scheduler_current"]["failed_workflows"] == 1
        assert "scheduler_errors_or_long_running_work" in report["gaps"]
        assert "PRIVATE_ERROR" not in json.dumps(report, default=str)
        runs.append(RuntimeRun(
            workflow="stuck_scheduler_test", trigger="scheduler", status="running",
            started_at=now - timedelta(days=2),
        ))
        async with sessions.begin() as session:
            session.add(runs[-1])
        report = await health_report(sessions, settings, now=now)
        assert report["scheduler_current"]["running_over_15_minutes"] == 1
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(RuntimeRun).where(
                RuntimeRun.id.in_([run.id for run in runs if run.id is not None])
            ))


async def test_update_only_history_remains_visible_and_future_dates_still_warn(sessions):  # noqa: F811
    now = datetime(2001, 2, 1, tzinfo=UTC)
    key = uuid4().hex
    source = Source(
        name="Synthetic feed", url="https://example.com/" + key,
        external_account=key, provider="rss", enabled=True, config={},
    )
    observation = None
    try:
        async with sessions.begin() as session:
            session.add(source)
            await session.flush()
            observation = MarketObservation(
                source_id=source.id, source_identity=key, provider_key=key, revision=1,
                fingerprint=key, title="Synthetic update", observed_at=now,
                updated_at=now - timedelta(minutes=1), published_at=None,
                origin="example.com", public=True, eligible=False, metadata_json={},
            )
            session.add(observation)
        settings = Settings(_env_file=None, DATABASE_URL=URL)
        report = await health_report(sessions, settings, now=now)
        assert report["observations_24h"]["update_only"] == 1
        assert "publication_time_missing_24h" in report["history_warnings"]
        assert "live_publication_time_gaps" not in report["gaps"]
        async with sessions.begin() as session:
            current = await session.get(MarketObservation, observation.id)
            current.published_at = now + timedelta(minutes=1)
        report = await health_report(sessions, settings, now=now)
        assert report["observations_24h"]["future_dated"] == 1
        assert "live_publication_time_gaps" in report["gaps"]
    finally:
        async with sessions.begin() as session:
            if observation is not None:
                await session.execute(delete(MarketObservation).where(
                    MarketObservation.id == observation.id
                ))
            await session.execute(delete(Source).where(Source.id == source.id))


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
