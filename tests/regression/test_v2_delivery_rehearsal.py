"""Seven synthetic daily cycles through real projections, storage, rendering and replies.

Requires the disposable PostgreSQL URL used by the other integration tests. Set
NEWS_AGENT_REHEARSAL_RESULT to save measured JSON results. No live Telegram or model calls.
"""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401
from test_v2_scoring_postgres import seed

from news_agent.scheduler.reports import DailyResearchReportService
from news_agent.settings import Settings
from news_agent.storage.models import RuntimeRun
from news_agent.v2.models import EventEvidence, EventIssuer, EventRevision, MarketObservation
from news_agent.v2.projection import publish_projection
from news_agent.v2.reads import read_query
from news_agent.v2.references import lookup_reply
from news_agent.v2.telegram import handle_v2

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_seven_cycle_projection_delivery_and_reply_rehearsal(sessions, monkeypatch):  # noqa: F811
    ids, started, issuer = await seed(sessions)
    async with sessions.begin() as session:
        await session.execute(
            delete(RuntimeRun).where(RuntimeRun.workflow == "daily_research_report")
        )
        original = await session.get(EventRevision, ids[0])
        event_key = original.event_key
        observation_id = await session.scalar(
            select(EventEvidence.observation_id).where(EventEvidence.event_revision_id == ids[0])
        )
        # Invalid public link must become a visible evidence gap, never a fabricated URL.
        observation = await session.get(MarketObservation, observation_id)
        observation.url = "not-a-source-url"
        # Keep one report event; the second deliberately has no supporting evidence.
        await session.execute(delete(EventIssuer).where(EventIssuer.event_revision_id == ids[1]))
        await session.execute(
            delete(EventEvidence).where(EventEvidence.event_revision_id == ids[1])
        )

    settings = Settings(
        _env_file=None,
        telegram_bot_token="123:synthetic",
        v2_reports_enabled=True,
        v2_telegram_enabled=True,
        daily_research_report_enabled=True,
        daily_research_report_chat_id=42,
        daily_research_report_timezone="UTC",
        daily_research_report_time="00:00",
    )
    bot = AsyncMock()
    bot.__aenter__.return_value = bot
    next_message = 1000

    async def send(**kwargs):
        nonlocal next_message
        next_message += 1
        return SimpleNamespace(message_id=next_message)

    bot.send_message.side_effect = send
    monkeypatch.setattr("news_agent.scheduler.reports.Bot", lambda **kwargs: bot)
    service = DailyResearchReportService(sessions, settings)
    # Simulate from the first minute of the next hour so the ten-minute retry stays on the same day.
    started = (started + timedelta(hours=1)).replace(minute=0)
    now = started + timedelta(minutes=1)
    queries = []

    async def local_read(settings, factory, tool, args):
        queries.append((tool, args))
        async with factory() as session:
            return await read_query(session, tool, args, now=now)

    # Clock adapter only: exercise the same read function on the real isolated DB.
    monkeypatch.setattr("news_agent.v2.telegram.query_view", local_read)
    message = SimpleNamespace(text="source SYNTH", reply_to_message=None, reply_text=AsyncMock())
    update = SimpleNamespace(
        message=message,
        effective_chat=SimpleNamespace(id=42, type="private"),
        effective_user=SimpleNamespace(id=42),
    )
    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "settings": settings,
                "session_factory": sessions,
            }
        )
    )
    cycles = []
    previous_run = None
    first_reference = None
    for cycle in range(7):
        now = started + timedelta(days=cycle, minutes=1)
        if cycle:
            async with sessions.begin() as session:
                event = EventRevision(
                    event_key=event_key,
                    revision=cycle + 1,
                    event_type="earnings",
                    known_at=now - timedelta(seconds=1),
                    status="active",
                )
                session.add(event)
                await session.flush()
                session.add(
                    EventEvidence(
                        event_revision_id=event.id,
                        observation_id=observation_id,
                        relationship="supports",
                    )
                )
                session.add(
                    EventIssuer(
                        event_revision_id=event.id,
                        observation_id=observation_id,
                        issuer_id=issuer,
                        relationship="direct",
                    )
                )
        run_id = await publish_projection(sessions, cutoff=now, previous_run_id=previous_run)
        assert run_id
        async with sessions() as session:
            published = await read_query(
                session, "get_market_changes", {"run_id": run_id, "limit": 100}, now=now
            )
            assert ids[1] not in {event["event_id"] for event in published["events"]}
        assert (
            await publish_projection(sessions, cutoff=now, previous_run_id=previous_run) == run_id
        )
        previous_run = run_id
        before = bot.send_message.await_count
        await service.deliver_if_due(now)
        async with sessions() as session:
            report = await session.scalar(
                select(RuntimeRun).where(
                    RuntimeRun.workflow == "daily_research_report",
                    RuntimeRun.trigger == now.date().isoformat(),
                )
            )
            assert report.status == "completed"
            saved = report.run_metadata
            assert saved["v2_context"]["run_id"] == run_id
            assert ids[1] not in saved["v2_context"]["event_ids"]
            assert "Source link unavailable" not in saved["text"]
            assert "Reply with ‘source <ticker>’" in saved["text"]
            assert saved["v2_context"]["renderer_version"] == "daily-summary-v1"
            assert "Not assessed" in saved["text"]
            assert ("Compared with delivered report" if cycle else "Baseline unavailable") in saved[
                "text"
            ]
        sent = bot.send_message.await_count - before
        await service.deliver_if_due(now + timedelta(minutes=10))
        assert bot.send_message.await_count == before + sent
        event_chunk = next(i for i, c in enumerate(saved["v2_chunks"]) if c["event_ids"])
        message_id = saved["message_ids"][event_chunk]
        reference = await lookup_reply(sessions, 42, message_id)
        assert reference["run_id"] == run_id
        assert await lookup_reply(sessions, 43, message_id) is None
        message.reply_to_message = SimpleNamespace(message_id=message_id)
        message.reply_text.reset_mock()
        assert await handle_v2(update, context)
        assert "Source link unavailable" in message.reply_text.await_args.args[0]
        assert queries[-1][1]["run_id"] == run_id
        assert queries[-1][1]["revision"] == cycle + 1
        if first_reference is None:
            first_reference = (message_id, run_id)
        cycles.append(
            {
                "cycle": cycle + 1,
                "chunks_confirmed": sent,
                "status": "completed",
                "duplicate_suppressed": True,
                "reply_revision": queries[-1][1]["revision"],
            }
        )

    # A reply to day one must remain pinned after six newer publications.
    message.reply_to_message = SimpleNamespace(message_id=first_reference[0])
    assert await handle_v2(update, context)
    assert queries[-1][1]["run_id"] == first_reference[1]
    assert queries[-1][1]["revision"] == 1
    message.reply_to_message = SimpleNamespace(message_id=999999)
    assert await handle_v2(update, context)
    assert "no saved evidence reference" in message.reply_text.await_args.args[0]

    # No new run today. Never replay a prior day's archive as a fresh delivery.
    now += timedelta(days=1)
    before = bot.send_message.await_count
    await service.deliver_if_due(now)
    assert bot.send_message.await_count == before

    # A transport timeout after a possible acceptance must never automatically resend.
    now += timedelta(days=1)
    await publish_projection(sessions, cutoff=now, previous_run_id=previous_run)
    bot.send_message.side_effect = TimeoutError("synthetic acceptance unknown")
    before = bot.send_message.await_count
    await service.deliver_if_due(now)
    await service.deliver_if_due(now + timedelta(minutes=10))
    assert bot.send_message.await_count == before + 1
    async with sessions() as session:
        unknown = await session.scalar(
            select(RuntimeRun).where(
                RuntimeRun.workflow == "daily_research_report",
                RuntimeRun.trigger == now.date().isoformat(),
            )
        )
        assert unknown.run_metadata["delivery_status"] == "unknown"
        assert unknown.run_metadata["chunks_sent"] == 0

    settings.daily_research_report_enabled = False
    await service.deliver_if_due(now + timedelta(days=1))
    assert bot.send_message.await_count == before + 1
    settings.v2_telegram_enabled = False
    message.reply_text.reset_mock()
    assert not await handle_v2(update, context)
    message.reply_text.assert_not_awaited()

    if output := os.environ.get("NEWS_AGENT_REHEARSAL_RESULT"):
        result = {
            "generated_at": datetime.now(UTC).isoformat(),
            "kind": "synthetic_offline_rehearsal",
            "cycles": cycles,
            "confirmed_chunks": sum(c["chunks_confirmed"] for c in cycles),
            "pinned_replies": len(queries),
            "timeout_status": unknown.run_metadata["delivery_status"],
        }
        with Path(output).open("x", encoding="utf-8") as stream:
            json.dump(result, stream, indent=2)
