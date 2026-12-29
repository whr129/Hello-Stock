"""Offline migration rehearsals. No database, network or dispatch."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from test_v2_telegram import update_context

from news_agent.scheduler import jobs
from news_agent.settings import Settings
from news_agent.v2 import capture, discovery, projection, telegram, theme_review
from news_agent.v2.scoring import ResearchScoringService

NOW = datetime(2026, 4, 30, tzinfo=UTC)


@pytest.mark.parametrize("legacy", ["observe", "publish"])
@pytest.mark.parametrize("mode", ["shadow", "private"])
def test_theme_writers_are_exclusive(legacy, mode):
    with pytest.raises(ValidationError, match="THEME_DISCOVERY_MODE=off"):
        Settings(_env_file=None, DISCOVERY_MODE=mode, THEME_DISCOVERY_MODE=legacy)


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


@pytest.mark.parametrize("mode", ["private", "shadow"])
async def test_manual_review_blocked_even_when_mode_changes_while_waiting(monkeypatch, mode):
    settings = Settings(_env_file=None, discovery_mode="capture")
    monkeypatch.setattr(theme_review, "get_settings", lambda: settings)

    async def switch(session, key):
        settings.discovery_mode = mode

    lock = AsyncMock(side_effect=switch)
    monkeypatch.setattr(theme_review, "_lock", lock)
    session = AsyncMock()
    for _ in range(2):
        with pytest.raises(ValueError, match="manual approvals"):
            await theme_review.review(session, "theme", 1, [1], exposure={}, now=NOW)
    lock.assert_awaited_once()
    session.scalar.assert_not_called()


@pytest.mark.parametrize(
    "legacy,mode,enabled,opt_in,expected",
    [
        ("observe", "off", True, True, 5),
        ("publish", "capture", True, True, 5),
        ("off", "capture", True, True, 5),
        ("off", "shadow", True, True, 5),
        ("off", "private", True, True, 5),
        ("off", "off", True, True, 0),
        ("off", "capture", False, True, 0),
        ("off", "capture", True, False, 0),
        ("off", "capture", True, "false", 0),
    ],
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


@pytest.mark.parametrize(
    "legacy,enabled,status,theme_status,expected",
    [
        ("off", None, "ok", "active", "not enabled"),
        ("publish", False, "ok", "active", "not enabled"),
        ("publish", None, "ok", "active", "Fixture"),
        ("off", True, "ok", "active", "V2 theme archive"),
        ("off", True, "unavailable", "active", "Research unavailable"),
        ("off", True, "ok", "withdrawn", "Research unavailable"),
    ],
)
async def test_theme_reads_remain_private_and_dated(
    monkeypatch, legacy, enabled, status, theme_status, expected
):
    update, context = update_context()
    update.message.text = "/themes"
    context.application.bot_data["settings"] = Settings(
        _env_file=None,
        theme_discovery_mode=legacy,
        v2_theme_reads_enabled=enabled,
        v2_telegram_enabled=True,
        telegram_owner_user_id=42,
    )
    query = AsyncMock(
        return_value={
            "status": status,
            "as_of": NOW.isoformat(),
            "items": [{"name": "Fixture", "status": theme_status}],
        }
    )
    monkeypatch.setattr(telegram, "query_view", query)
    assert await telegram.handle_v2(update, context)
    text = update.message.reply_text.await_args.args[0]
    assert expected in text
    if expected == "not enabled":
        query.assert_not_awaited()
    if expected in {"not enabled", "Research unavailable"}:
        assert "Fixture" not in text
    else:
        assert "Fixture" in text and NOW.isoformat() in text
        assert ("archive" in text) == (legacy == "off")
    query.reset_mock()
    update.effective_user.id += 1
    assert await telegram.handle_v2(update, context)
    query.assert_not_awaited()


async def test_scoring_only_rehearsal_preserves_budget_and_disabled_policy(monkeypatch):
    settings = Settings(
        _env_file=None,
        research_decisions_enabled=True,
        research_monthly_budget_usd=0,
    )
    factory = MagicMock()
    factory.return_value.__aenter__.return_value.scalars = AsyncMock(return_value=[1, 2])
    publish = AsyncMock(return_value=71)
    monkeypatch.setattr(projection, "publish_projection", publish)
    client = MagicMock()
    service = ResearchScoringService(factory, settings, client=client)
    assert await jobs._research_cycle(factory, service.process_once, publish=False) == {
        "budget_exhausted": 1,
    }
    assert not client.mock_calls
    publish.assert_not_awaited()
    settings.research_decisions_enabled = False
    assert await jobs._research_cycle(factory, service.process_once, publish=False) == {
        "disabled": 1,
    }
    assert await jobs._research_cycle(factory, service.process_once, publish=True) == {
        "disabled": 1,
        "run_id": 71,
    }
    factory.assert_called_once()
    publish.assert_awaited_once()
    assert publish.await_args.kwargs["cutoff"].tzinfo is UTC


@pytest.mark.parametrize("enrolled", [False, True])
async def test_shadow_mode_preserves_v2_publication_and_requires_enrollment(monkeypatch, enrolled):
    settings = Settings(
        _env_file=None,
        discovery_mode="shadow",
        change_capture_enabled=True,
        theme_discovery_mode="off",
        issuer_feeds_enabled=enrolled,
        discovery_capture_roster="pilot" if enrolled else "",
        discovery_writer_epoch=1 if enrolled else None,
        market_alerts_enabled=False,
        research_decisions_enabled=False,
    )
    factory = MagicMock()
    factory.kw = {"bind": SimpleNamespace(dispose=AsyncMock())}
    monkeypatch.setattr(jobs, "create_session_factory", lambda _: factory)
    monkeypatch.setattr(jobs, "_bulk_scheduler_loop", AsyncMock())
    periodic = AsyncMock()
    monkeypatch.setattr(jobs, "_market_periodic", periodic)
    publish = AsyncMock(return_value=71)
    monkeypatch.setattr(projection, "publish_projection", publish)
    await jobs.scheduler_loop(settings)
    tasks = {call.args[0]: call.args[1:3] for call in periodic.await_args_list}
    assert {key: interval for key, (_, interval) in tasks.items()} == {
        "headline_discovery": 905,
        "research_projection": 900,
        **({"issuer_releases": 3600, "discovery_capture": 300} if enrolled else {}),
    }
    assert await tasks["research_projection"][0]() == {"disabled": 1, "run_id": 71}
    publish.assert_awaited_once()
