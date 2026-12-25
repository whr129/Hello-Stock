from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_v2_reads import NOW, run_fixture, session_for

from news_agent.bot.handlers import TELEGRAM_SAFE_MESSAGE_LIMIT
from news_agent.v2.reads import read_query
from news_agent.v2.telegram import event_text, handle_v2, render_changes, source_lines


def view():
    return {
        "run_id": 1,
        "as_of": "2026-12-22T12:00:00Z",
        "list_version": "v1",
        "score_version": "s1",
        "stale": False,
        "coverage_gaps": ["missing_source"],
        "events": [
            {
                "event_id": 7,
                "event_key": "e1",
                "revision": 2,
                "status": "active",
                "known_at": "2026-12-22T11:00:00Z",
                "materiality": None,
                "issuer_ids": ["mu"],
                "evidence": [{"title": "Memory shipment correction", "url": None}],
            }
        ],
        "items": [
            {
                "industry": "Semiconductors",
                "checked": 1,
                "eligible": 2,
                "companies": [{"ticker": "MU", "name": "Micron", "event_ids": [7]}],
            }
        ],
    }


def test_render_pins_context_and_exposes_gaps_and_missing_links():
    result = render_changes(view() | {"coverage": {"eligible": 6, "issuer_feeds_matched": 5}})
    assert "5/6 companies with current issuer feeds" in result["text"]
    assert result["context"]["run_id"] == 1
    assert result["context"]["event_ids"] == [7]
    assert "Baseline unavailable" in result["text"]
    assert "Semiconductors" in result["text"]
    assert "Corrected" in result["text"]
    assert "Not assessed" in result["text"]
    assert "Source link unavailable" in result["text"]
    assert result["chunks"][1]["event_ids"] == [7]
    comparison = render_changes(view(), baseline=view())["text"]
    assert "Unchanged" in comparison and "New ·" not in comparison


async def test_daily_summary_omits_evidence_and_reply_retrieves_original_sources(monkeypatch):
    data = view()
    evidence = [{
        "title": "Memory shipment correction https://unverified.example/story",
        "url": "https://issuer.example/release",
        "excerpt": "The issuer revised the shipment estimate downward.",
        "published_at": data["as_of"],
    }]
    data["events"][0]["evidence"] = evidence
    result = render_changes(data, summary_only=True)
    assert "Daily research summary" in result["text"]
    assert "MU · Micron" in result["text"]
    assert "Corrected" in result["text"]
    assert "Memory shipment correction" in result["text"]
    assert "Not assessed" in result["text"]
    assert "Required source coverage is incomplete" in result["text"]
    assert "https://" not in result["text"]
    assert evidence[0]["excerpt"] not in result["text"]
    assert len(result["chunks"]) == 1
    assert result["chunks"][0]["event_ids"] == [7]
    assert result["context"]["revisions"] == {"7": 2}
    assert result["context"]["renderer_version"] == "daily-summary-v1"
    assert "https://issuer.example/release" in render_changes(data)["text"]

    update, context = update_context()
    update.message.text = "source MU"
    update.message.reply_to_message = SimpleNamespace(message_id=721)
    reference = result["context"] | {"event_ids": result["chunks"][0]["event_ids"]}
    monkeypatch.setattr("news_agent.v2.references.lookup_reply", AsyncMock(return_value=reference))
    query = AsyncMock(return_value=data | {"event": data["events"][0], "items": evidence})
    monkeypatch.setattr("news_agent.v2.telegram.query_view", query)
    assert await handle_v2(update, context)
    assert query.await_args.args[2:] == (
        "get_event_evidence", {"run_id": 1, "event_id": 7, "revision": 2}
    )
    reply = update.message.reply_text.await_args.args[0]
    assert evidence[0]["url"] in reply and evidence[0]["excerpt"] in reply
    assert "unverified.example" not in reply


def long_report():
    data = view()
    event = data["events"][0]
    data["events"] = [
        {
            **event,
            "event_id": i,
            "event_key": f"issue{i}",
            "issuer_ids": [f"company{i}"],
            "revision": 1,
            "evidence": [{"title": f"Story {i}", "url": "https://example.org/" + str(i) * 1900}],
        }
        for i in (1, 2, 3)
    ]
    data["items"][0]["companies"] = [
        {"ticker": f"T{i}", "name": f"Company {i}", "event_ids": [i]} for i in (1, 2, 3)
    ]
    return data


def test_chunks_and_saved_context_only_reference_visible_claims(monkeypatch):
    data = long_report()
    result = render_changes(data)
    assert [chunk["event_ids"] for chunk in result["chunks"]] == [[], [1], [2]]
    assert result["context"]["revisions"] == {"1": 1, "2": 1}
    assert "Story 3" not in result["text"]
    # Force the disclaimer onto its own message without changing the two company blocks.
    monkeypatch.setattr(
        "news_agent.bot.handlers.TELEGRAM_SAFE_MESSAGE_LIMIT",
        len(result["chunks"][1]["text"]),
    )
    chunks = render_changes(data)["chunks"]
    assert "Informational research" in chunks[-1]["text"]
    assert chunks[-1]["event_ids"] == []
    assert all(len(c["text"]) <= TELEGRAM_SAFE_MESSAGE_LIMIT for c in chunks)


def test_sources_do_not_invent_links_or_render_credentials():
    assert source_lines([{"url": "https://user:password@example.com"}]) == [
        "Source link unavailable."
    ]
    text = event_text(
        {"event_id": 1, "revision": 3, "status": "withdrawn", "materiality": None, "evidence": []}
    )
    assert "Withdrawn" in text
    assert "Not assessed" in text


def update_context(*, enabled=True, chat_type="private", user_id=42):
    message = SimpleNamespace(text="/changes", reply_to_message=None, reply_text=AsyncMock())
    update = SimpleNamespace(
        message=message,
        effective_chat=SimpleNamespace(id=42, type=chat_type),
        effective_user=SimpleNamespace(id=user_id),
    )
    settings = SimpleNamespace(
        v2_telegram_enabled=enabled,
        daily_research_report_chat_id=42,
        market_alert_chat_id=0,
        theme_discovery_mode="off",
    )
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"settings": settings, "session_factory": object()})
    )
    return update, context


@pytest.mark.asyncio
async def test_disabled_and_legacy_requests_remain_on_existing_route():
    update, context = update_context(enabled=False)
    assert await handle_v2(update, context) is False
    update.message.reply_text.assert_not_awaited()
    context.application.bot_data["settings"].v2_telegram_enabled = True
    update.message.text = "/sources"
    assert await handle_v2(update, context) is False
    update.message.reply_to_message = SimpleNamespace(message_id=721)
    assert await handle_v2(update, context) is False


async def test_source_buttons_only_appear_on_their_own_message(monkeypatch):
    data = long_report()
    monkeypatch.setattr("news_agent.v2.telegram.query_view", AsyncMock(return_value=data))
    update, context = update_context()
    assert await handle_v2(update, context)
    calls = update.message.reply_text.await_args_list
    assert len(calls) == 2
    for i, call in enumerate(calls):
        markup = call.kwargs["reply_markup"]
        urls = [button.url for row in markup.inline_keyboard for button in row]
        assert urls == [data["events"][i]["evidence"][0]["url"]]
        assert urls[0] in call.args[0]


async def test_timeline_shows_latest_withdrawal_and_pins_older_superseded_page(monkeypatch):
    run = run_fixture()
    original = run.payload["events"][0]
    run.payload["events"] = [
        {
            **original,
            "event_key": f"event-{i}",
            "event_id": i,
            "revision": 1,
            "known_at": (NOW - timedelta(minutes=6 - i)).isoformat(),
        }
        for i in range(1, 7)
    ]
    run.payload["events"][-1].update(
        status="withdrawn", revision=2, event_key="event-1", materiality=None
    )
    session = session_for(run)
    session.execute.return_value = [
        SimpleNamespace(issuer_id="issuer-1", ticker="TEST", aliases=[])
    ]

    async def query(settings, factory, tool, args):
        return await read_query(session, tool, args, now=NOW)

    reader = AsyncMock(side_effect=query)
    monkeypatch.setattr("news_agent.v2.telegram.query_view", reader)
    update, context = update_context()
    update.message.text = "/timeline TEST"
    assert await handle_v2(update, context)
    first = update.message.reply_text.await_args.args[0]
    assert "Withdrawn · event 6" in first and "event 1 revision" not in first
    page = f"/timeline TEST --page {run.id} 5"
    assert page in first
    update.message.text = page
    assert await handle_v2(update, context)
    second = update.message.reply_text.await_args.args[0]
    assert "Superseded by event 6 revision 2 (withdrawn)" in second
    assert "event 1 revision 1" in second
    assert reader.await_args.args[3]["run_id"] == run.id
    assert reader.await_args.args[3]["offset"] == 5
    assert "Older events" not in second
    update.message.text = "/timeline TEST --page 0 5"
    assert await handle_v2(update, context)
    assert reader.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "chat_type,user_id,owner,market",
    [("group", 42, 42, 0), ("private", 99, 42, 0), ("private", 42, 99, 0), ("private", 42, 0, 99)],
)
async def test_v2_requires_configured_private_chat(monkeypatch, chat_type, user_id, owner, market):
    query = AsyncMock(return_value=view())
    monkeypatch.setattr("news_agent.v2.telegram.query_view", query)
    update, context = update_context(chat_type=chat_type, user_id=user_id)
    settings = context.application.bot_data["settings"]
    settings.telegram_owner_user_id = owner
    settings.market_alert_chat_id = market
    assert await handle_v2(update, context)
    query.assert_not_awaited()


@pytest.mark.asyncio
async def test_changes_uses_read_view_and_themes_require_publish(monkeypatch):
    query = AsyncMock(return_value=view())
    monkeypatch.setattr("news_agent.v2.telegram.query_view", query)
    update, context = update_context()
    settings = context.application.bot_data["settings"]
    settings.telegram_owner_user_id = 42
    settings.daily_research_report_chat_id = 99
    assert await handle_v2(update, context)
    assert query.await_args.args[2] == "get_market_changes"
    update.message.text = "/themes"
    query.reset_mock()
    assert await handle_v2(update, context)
    query.assert_not_awaited()


async def test_followup_reads_only_the_confirmed_chunk_and_revision(monkeypatch):
    update, context = update_context()
    update.message.text = "source MU"
    update.message.reply_to_message = SimpleNamespace(message_id=721)
    reference = {
        "run_id": 81,
        "event_ids": [7, 8],
        "revisions": {"7": 2, "8": 1},
        "tickers": {"MU": [7], "NVDA": [8]},
    }
    monkeypatch.setattr("news_agent.v2.references.lookup_reply", AsyncMock(return_value=reference))
    query = AsyncMock(return_value={"event": view()["events"][0], "items": []})
    monkeypatch.setattr("news_agent.v2.telegram.query_view", query)
    assert await handle_v2(update, context)
    query.assert_awaited_once()
    assert query.await_args.args[2:] == (
        "get_event_evidence",
        {"run_id": 81, "event_id": 7, "revision": 2},
    )


async def test_cutover_reuses_public_reads_for_old_research_commands(monkeypatch):
    update, context = update_context()
    context.application.bot_data["settings"].v2_reports_enabled = True
    query = AsyncMock(return_value={"status": "unavailable", "items": []})
    monkeypatch.setattr("news_agent.v2.telegram.query_view", query)
    for text in ("/research", "/candidates", "/researchstatus", "/signals MU", "/research MU"):
        update.message.text = text
        assert await handle_v2(update, context)
        expected = "get_company_timeline" if text.endswith(" MU") else "get_market_changes"
        assert query.await_args.args[2] == expected
    update.message.text = "/sourcehealth"
    assert not await handle_v2(update, context)
    assert "Coverage cannot be inferred" in render_changes({"status": "unavailable"})["text"]


async def test_unpublished_timeline_does_not_claim_company_had_no_events(monkeypatch):
    update, context = update_context()
    update.message.text = "/timeline MU"
    query = AsyncMock(return_value={"status": "unavailable", "items": []})
    monkeypatch.setattr("news_agent.v2.telegram.query_view", query)
    assert await handle_v2(update, context)
    reply = update.message.reply_text.await_args.args[0]
    assert "MU" in reply and "Research unavailable" in reply
    assert "coverage cannot be inferred" in reply
    assert "No retained events" not in reply
    assert "No recorded coverage gaps" not in reply


def test_report_is_concise_and_details_retain_probabilities():
    event = view()["events"][0]
    event["score_drivers"] = {"formula": "Expected materiality", "probabilities": {"0": 1.0}}
    event["evidence"] = [{"title": "Correction", "origin": "spoofed.example",
                          "url": "https://issuer.example/filing"}]
    rendered = event_text(event)
    assert "Probabilities" not in rendered
    assert "Probabilities" in event_text(event, detailed=True)
    assert "issuer.example" in rendered and "spoofed.example" not in rendered
