import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.scheduler.service import (
    RefreshSummary,
    SchedulerControlService,
    _due_pipelines,
    parse_config_value,
    run_scheduler_tick,
)
from news_agent.settings import Settings


async def test_issuer_polls_isolate_feed_failures_and_report_only_counts(monkeypatch):
    from news_agent.scheduler.jobs import _collect_issuers
    from news_agent.v2 import issuer_feeds

    assert not Settings(_env_file=None).issuer_feeds_enabled
    factory = SimpleNamespace(begin=Mock(side_effect=lambda: nullcontext(object())))
    collector = AsyncMock(side_effect=[
        {"AMD": {"error": "private provider detail"}},
        {"INTC": {"observations_processed": 1, "page_errors": 1}},
        {"INTU": {"observations_processed": 2, "page_errors": 0, "deferred_pages": 7,
                  "pending_pages": 4, "skipped": {"non_release": 2}}},
        {"KLAC": {"observations_processed": 1, "page_errors": 0, "missed_releases": 1}},
        {"TSLA": {"waiting": 1}},
    ])
    monkeypatch.setattr(issuer_feeds, "ISSUER_FEEDS", ["AMD", "INTC", "INTU", "KLAC", "TSLA"])
    monkeypatch.setattr(issuer_feeds, "collect_issuer_feeds", collector)
    assert await _collect_issuers(factory) == {
        "sources": 4, "observations_processed": 4, "failed": 3,
        "pending_pages": 4, "deferred_pages": 7, "non_releases": 2,
    }
    assert factory.begin.call_count == 5


@pytest.mark.asyncio
async def test_scheduler_reuses_one_pool_across_ticks_and_refreshes(monkeypatch) -> None:
    from news_agent.scheduler import jobs, service

    engine = SimpleNamespace(dispose=AsyncMock())
    create = Mock(return_value=engine)
    monkeypatch.setattr("news_agent.storage.database.create_async_engine", create)
    monkeypatch.setattr(service, "_due_pipelines", lambda *_: ["breaking_resources"])
    monkeypatch.setattr(SchedulerControlService, "can_start_refresh", AsyncMock(return_value=True))
    monkeypatch.setattr(SchedulerControlService, "cleanup_expired_content", AsyncMock())
    monkeypatch.setattr(service.MemoryConsolidationService, "process_due_jobs", AsyncMock())
    monkeypatch.setattr(service.DailyResearchReportService, "deliver_if_due", AsyncMock())
    graph = Mock(return_value=SimpleNamespace(ainvoke=AsyncMock(side_effect=[ValueError(), {}])))
    monkeypatch.setattr(jobs, "build_scheduler_graph", graph)
    sleep = AsyncMock(side_effect=[None, asyncio.CancelledError])
    monkeypatch.setattr(jobs.asyncio, "sleep", sleep)

    settings = Settings(_env_file=None, market_alerts_enabled=False)
    with pytest.raises(asyncio.CancelledError):
        await jobs.scheduler_loop(settings)

    create.assert_called_once()
    first, second = graph.call_args_list
    assert first.args[0] is second.args[0]
    engine.dispose.assert_awaited_once()


def test_parse_config_value_coerces_primitives() -> None:
    assert parse_config_value("true") is True
    assert parse_config_value("12") == 12
    assert parse_config_value("3.5") == 3.5
    assert parse_config_value("feed") == "feed"


def test_format_refresh_summary_includes_provider_counts() -> None:
    service = SchedulerControlService(Settings(openai_api_key=""), Mock())
    summary = RefreshSummary(
        job_type="manual_refresh",
        saved_article_count=4,
        summary_count=2,
        market_snapshot_count=3,
        error_count=1,
        provider_counts={"rss": 5, "twitter": 2},
        errors=["Business Feed: timeout"],
    )

    text = service.format_refresh_summary(summary)

    assert "Articles saved: 4" in text
    assert "rss: 5" in text
    assert "twitter: 2" in text
    assert "Error details:" in text
    assert "Business Feed: timeout" in text


@pytest.mark.asyncio
async def test_can_start_refresh_recovers_stale_running_jobs(monkeypatch) -> None:
    calls: list[str] = []

    class FakeJobRepository:
        def __init__(self, session) -> None:
            del session

        async def recover_stale_running_jobs(self, cutoff):
            del cutoff
            calls.append("recover")
            return 1

        async def has_running_job(self) -> bool:
            calls.append("check")
            return False

    class FakeSession:
        async def commit(self):
            calls.append("commit")

    class FakeSessionContext:
        async def __aenter__(self):
            return FakeSession()

        async def __aexit__(self, exc_type, exc, tb):
            del exc_type, exc, tb
            return False

    monkeypatch.setattr("news_agent.scheduler.service.JobRepository", FakeJobRepository)

    service = SchedulerControlService(Settings(openai_api_key=""), FakeSessionContext)

    assert await service.can_start_refresh() is True
    assert calls == ["recover", "commit", "check"]


def test_due_pipelines_respects_intervals_and_market_hours() -> None:
    settings = Settings(_env_file=None, market_price_pipeline_interval_seconds=600)
    now = datetime(2026, 5, 29, 14, 0, tzinfo=UTC)
    last_runs = {
        "market_prices": now - timedelta(seconds=599),
        "breaking_resources": now - timedelta(seconds=1800),
        "daily_resources": now - timedelta(seconds=3600),
    }

    assert _due_pipelines(settings, last_runs, now) == ["breaking_resources"]


def test_price_sampling_requires_explicit_interval_and_open_market() -> None:
    settings = Settings(_env_file=None)
    assert "market_prices" not in _due_pipelines(
        settings, {}, datetime(2026, 5, 29, 14, 0, tzinfo=UTC)
    )
    settings = Settings(_env_file=None, market_price_pipeline_interval_seconds=600)

    assert "market_prices" in _due_pipelines(
        settings,
        {},
        datetime(2026, 5, 29, 14, 0, tzinfo=UTC),
    )
    assert "market_prices" not in _due_pipelines(
        settings,
        {},
        datetime(2026, 5, 30, 14, 0, tzinfo=UTC),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("injected_now", [True, False])
async def test_run_scheduler_tick_triggers_due_tiered_pipelines(monkeypatch, injected_now) -> None:
    calls: list[str] = []
    tick_time = datetime(2026, 5, 29, 14, 0, tzinfo=UTC)
    report_time = tick_time if injected_now else tick_time + timedelta(days=1)
    times = iter([tick_time, report_time])

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return next(times)

    monkeypatch.setattr("news_agent.scheduler.service.datetime", Clock)

    class FakeSchedulerControlService:
        def __init__(self, settings, session_factory) -> None:
            del settings, session_factory

        async def can_start_refresh(self) -> bool:
            return True

        async def run_refresh(self, job_type: str = "manual_refresh", *, scheduled=False):
            assert scheduled is True
            calls.append(job_type)
            return RefreshSummary(job_type, 0, 0, 0, 0, {}, [])

        async def cleanup_expired_content(self):
            calls.append("cleanup")
            return {}

    class FakeMemoryConsolidationService:
        def __init__(self, session_factory, settings) -> None:
            del session_factory, settings

        async def process_due_jobs(self):
            calls.append("memory")

    class FakeDailyResearchReportService:
        def __init__(self, session_factory, settings) -> None:
            del session_factory, settings

        async def deliver_if_due(self, now):
            assert now == report_time
            calls.append("report")

    monkeypatch.setattr(
        "news_agent.scheduler.service.SchedulerControlService",
        FakeSchedulerControlService,
    )
    monkeypatch.setattr(
        "news_agent.scheduler.service.MemoryConsolidationService",
        FakeMemoryConsolidationService,
    )
    monkeypatch.setattr(
        "news_agent.scheduler.service.DailyResearchReportService",
        FakeDailyResearchReportService,
    )

    result = await run_scheduler_tick(
        Settings(_env_file=None),
        {},
        session_factory=Mock(),
        now=tick_time if injected_now else None,
    )

    assert calls == [
        "breaking_resources",
        "daily_resources",
        "memory",
        "report",
        "cleanup",
    ]
    assert set(result) == {"breaking_resources", "daily_resources"}


@pytest.mark.asyncio
async def test_daily_report_reuses_scheduler_factory_on_idle_tick(monkeypatch) -> None:
    from news_agent.scheduler import service

    settings = Settings(_env_file=None)
    factory = Mock()
    report = Mock(return_value=SimpleNamespace(deliver_if_due=AsyncMock()))
    monkeypatch.setattr(service, "_due_pipelines", lambda *_: [])
    monkeypatch.setattr(service.MemoryConsolidationService, "process_due_jobs", AsyncMock())
    monkeypatch.setattr(service, "DailyResearchReportService", report)
    monkeypatch.setattr(SchedulerControlService, "cleanup_expired_content", AsyncMock())

    await run_scheduler_tick(settings, {}, session_factory=factory)

    report.assert_called_once_with(factory, settings)
    report.return_value.deliver_if_due.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("scheduled", [False, True])
async def test_refresh_forwards_scheduled_origin_to_graph(monkeypatch, scheduled):
    from news_agent.scheduler import jobs

    graph = SimpleNamespace(ainvoke=AsyncMock(return_value={}))
    monkeypatch.setattr(jobs, "build_scheduler_graph", Mock(return_value=graph))
    control = SchedulerControlService(Settings(_env_file=None), Mock())
    if scheduled:
        await control.run_refresh("breaking_resources", scheduled=True)
    else:
        await control.run_refresh("breaking_resources")
    graph.ainvoke.assert_awaited_once_with({
        "job_type": "breaking_resources", "errors": [],
        "metadata": {"scheduled": True} if scheduled else {},
    })


async def test_cleanup_compacts_only_polls_before_general_runtime_expiry(monkeypatch):
    from news_agent.scheduler import service

    session = SimpleNamespace(commit=AsyncMock(), execute=AsyncMock(return_value=Mock(rowcount=3)))
    factory = Mock(return_value=nullcontext(session))
    repositories = {}
    for name in (
        "RuntimeRunRepository", "SummaryRepository", "ArticleRepository", "MarketRepository",
        "JobRepository", "ShortTermSessionRepository", "ConversationEventRepository",
    ):
        repository = AsyncMock()
        repositories[name] = repository
        monkeypatch.setattr(service, name, Mock(return_value=repository))
    runtime = repositories["RuntimeRunRepository"]
    runtime.compact_poll_counters.return_value = 5
    runtime.delete_started_before.return_value = 2
    settings = Settings(_env_file=None)
    result = await SchedulerControlService(settings, factory).cleanup_expired_content()
    poll_cutoff, rollup_cutoff = runtime.compact_poll_counters.call_args.args
    ordinary_cutoff = runtime.delete_started_before.call_args.args[0]
    assert poll_cutoff - rollup_cutoff == timedelta(days=83)
    assert poll_cutoff - ordinary_cutoff == timedelta(days=23)
    assert runtime.compact_poll_counters.call_args.kwargs == {"limit": 5000}
    assert result["runtime_poll_runs"] == 5 and result["runtime_runs"] == 2
    assert result["article_readings"] == 3
    assert [call[0] for call in runtime.method_calls] == [
        "compact_poll_counters", "delete_started_before"
    ]
    session.commit.assert_awaited_once()


async def test_new_feeds_poll_separately_from_the_original_alert_sources(monkeypatch):
    from news_agent.scheduler.jobs import _collect_issuers
    from news_agent.v2 import issuer_feeds

    factory = SimpleNamespace(begin=lambda: nullcontext(object()))
    calls = []

    async def poll(session, *, tickers, limit):
        ticker, = tickers
        calls.append(ticker)
        return {ticker: {"observations_processed": 1}}

    monkeypatch.setattr(issuer_feeds, "collect_issuer_feeds", poll)
    await _collect_issuers(factory)
    assert sorted(calls) == "AMD INTC INTU KLAC MCHP MRVL NVDA TER TSLA".split()
    await _collect_issuers(factory, collection_only=True)
    assert sorted(calls) == sorted(issuer_feeds.ISSUER_FEEDS)


async def test_shutdown_finishes_only_the_current_issuer(monkeypatch):
    from news_agent.scheduler.jobs import _collect_issuers
    from news_agent.v2 import issuer_feeds

    stop = asyncio.Event()
    factory = SimpleNamespace(begin=Mock(side_effect=lambda: nullcontext(object())))

    async def poll(session, *, tickers, limit):
        stop.set()
        return {tickers[0]: {"observations_processed": 1}}

    monkeypatch.setattr(issuer_feeds, "collect_issuer_feeds", poll)
    result = await _collect_issuers(factory, collection_only=True, stop=stop)
    assert factory.begin.call_count == result["sources"] == 1
