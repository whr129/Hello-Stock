"""Offline migration rehearsals. No database, network or dispatch."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from news_agent.scheduler import jobs
from news_agent.settings import Settings
from news_agent.v2 import capture, discovery
from news_agent.v2.scoring import ResearchScoringService

NOW = datetime(2026, 4, 30, tzinfo=UTC)


async def test_scheduled_writer_rechecks_local_mode_before_and_after_work(monkeypatch):
    settings = Settings(_env_file=None, theme_discovery_mode="observe", discovery_mode="capture")
    factory = MagicMock()
    writer = AsyncMock(return_value={"candidates": 2})
    monkeypatch.setattr(discovery, "discover_themes", writer)
    assert await jobs._legacy_theme_cycle(factory, settings) == {"candidates": 2}

    async def switch(*args, **kwargs):
        settings.theme_discovery_mode = "off"
        settings.discovery_mode = "shadow"

    writer.side_effect = switch
    with pytest.raises(ValueError, match="Legacy theme writes"):
        await jobs._legacy_theme_cycle(factory, settings)
    assert factory.begin.return_value.__aexit__.await_args.args[0] is ValueError
    with pytest.raises(ValueError, match="Legacy theme writes"):
        await jobs._legacy_theme_cycle(factory, settings)
    assert writer.await_count == 2


async def test_offline_scorer_preserves_budget_and_disabled_policy():
    settings = Settings(
        _env_file=None,
        research_decisions_enabled=True,
        research_monthly_budget_usd=0,
    )
    factory = MagicMock()
    factory.return_value.__aenter__.return_value.scalars = AsyncMock(return_value=[1, 2])
    client = MagicMock()
    service = ResearchScoringService(factory, settings, client=client)
    assert await service.process_once() == {
        "budget_exhausted": 1,
    }
    assert not client.mock_calls
    settings.research_decisions_enabled = False
    assert await service.process_once() == {
        "disabled": 1,
    }
    factory.assert_called_once()


async def test_capture_skips_projection_and_requires_explicit_discovery_enrollment(
    monkeypatch
):
    settings = Settings(
        _env_file=None,
        discovery_mode="shadow",
        change_capture_enabled=True,
        headline_review_launch_json="{}",
        article_reading_launch_json="{}",
        theme_discovery_mode="off",
        issuer_feeds_enabled=True,
        discovery_capture_roster="reviewed",
        discovery_writer_epoch=1,
        market_alerts_enabled=False,
        research_decisions_enabled=False,
    )
    factory = MagicMock()
    factory.kw = {"bind": SimpleNamespace(dispose=AsyncMock())}
    monkeypatch.setattr(jobs, "create_session_factory", lambda _: factory)
    monkeypatch.setattr(jobs, "initialize_registry", AsyncMock())
    monkeypatch.setattr(jobs, "_bulk_scheduler_loop", AsyncMock())
    periodic = AsyncMock()
    monkeypatch.setattr(jobs, "_market_periodic", periodic)
    await jobs.scheduler_loop(settings)
    tasks = {call.args[0]: call.args[1:3] for call in periodic.await_args_list}
    assert {key: interval for key, (_, interval) in tasks.items()} == {
        "headline_discovery": 905,
        "headline_review": 60, "article_reading": 60,
        "issuer_releases": 900, "issuer_collection": 900, "discovery_capture": 300,
    }


@pytest.mark.parametrize(
    "legacy,mode,enabled,opt_in,expected",
    [("off", "capture", True, True, 5), ("off", "capture", True, False, 0)],
)
async def test_uncertain_capture_preserves_limits_and_exclusion(
    monkeypatch, legacy, mode, enabled, opt_in, expected
):
    settings = Settings(
        _env_file=None,
        theme_discovery_mode=legacy,
        discovery_mode=mode,
        change_capture_enabled=enabled,
    )
    save = AsyncMock(return_value=object())
    monkeypatch.setattr(capture, "capture_item", save)
    counts = {}
    source = SimpleNamespace(id=42, config={"discovery_enabled": opt_in})
    for i in range(7):
        await capture.capture_uncertain(
            None,
            source,
            settings=settings,
            counts=counts,
            decision=SimpleNamespace(method="deterministic_uncertain" if i else "other"),
            url=f"https://example.org/{i}",
            title="Fixture",
            text="",
            published_at=NOW,
            metadata={},
        )
    assert counts.get(source.id, 0) == save.await_count == expected
    assert all(call.kwargs["eligible"] is False for call in save.await_args_list)
    assert all(call.kwargs["url"] != "https://example.org/0" for call in save.await_args_list)
