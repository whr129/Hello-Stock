from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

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
    assert "Unchanged" in render_changes(view(), baseline=view())["text"]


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


@pytest.mark.asyncio
@pytest.mark.parametrize("chat_type,user_id", [("group", 42), ("private", 99)])
async def test_v2_requires_configured_private_chat(monkeypatch, chat_type, user_id):
    query = AsyncMock()
    monkeypatch.setattr("news_agent.v2.telegram.query_view", query)
    update, context = update_context(chat_type=chat_type, user_id=user_id)
    assert await handle_v2(update, context)
    query.assert_not_awaited()


@pytest.mark.asyncio
async def test_changes_uses_read_view_and_themes_require_publish(monkeypatch):
    query = AsyncMock(return_value=view())
    monkeypatch.setattr("news_agent.v2.telegram.query_view", query)
    update, context = update_context()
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
