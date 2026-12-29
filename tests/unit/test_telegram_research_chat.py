"""A real private handler, a recorded main-agent choice and a deterministic tool catalog."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from test_discovery_reports import PIN, card, read, response

from news_agent.agent.main_agent import MainAgent
from news_agent.bot import research_chat as chat
from news_agent.bot.handlers import handle_message
from news_agent.discovery.reports import Report
from news_agent.harness.service import StockNewsHarness
from news_agent.settings import Settings
from news_agent.v2 import client


@pytest.fixture
def bot(monkeypatch):
    settings = Settings(
        _env_file=None,
        telegram_owner_user_id=7,
        telegram_research_token="a" * 40,
        daily_research_report_timezone="America/Toronto",
        openai_api_key="",
        v2_telegram_enabled=True,
    )
    graph = SimpleNamespace(
        main_agent=MainAgent(settings),
        harness=StockNewsHarness(None, settings),
        ainvoke=AsyncMock(return_value={"response": "general"}),
    )
    data = {"settings": settings, "chat_graph": graph, "session_factory": MagicMock()}
    context = SimpleNamespace(application=SimpleNamespace(bot_data=data))

    async def send(text, *, reply=None, user=7, kind="private"):
        message = SimpleNamespace(
            text=text,
            reply_to_message=reply,
            reply_text=AsyncMock(return_value=SimpleNamespace(message_id=31)),
        )
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=user),
            effective_chat=SimpleNamespace(type=kind, id=user),
            message=message,
        )
        await handle_message(update, context)
        return message.reply_text.await_args.args[0] if message.reply_text.await_count else None

    async def lookup(_, tool, args):
        if tool == "search_evidence":
            return response(dict(card(0), publisher="Issuer", url="https://issuer.invalid/one"))
        return await read(tool, args)

    monkeypatch.setattr(chat, "read_discovery", AsyncMock(side_effect=lookup))
    monkeypatch.setattr(chat, "remember_report", AsyncMock())
    return data, send


async def test_menu_owner_and_general_agent_boundary(bot, monkeypatch):
    data, send = bot
    api = AsyncMock()
    await chat.install_menu(api, data["settings"])
    assert api.set_my_commands.await_args.kwargs["scope"].chat_id == 7
    assert not await send("/research", user=8)
    assert not await send("/status", kind="group")
    assert "evidence 1" in await send("/help")
    assert "/memory" in await send("/skills")
    assert await send("Hello there") == "general"
    old = AsyncMock(return_value=True)
    monkeypatch.setattr("news_agent.v2.telegram.handle_v2", old)
    await send("/timeline NVDA")
    old.assert_awaited_once()
    assert "YYYY-MM-DD" in await send("/research 2040-14-88")
    chat.read_discovery.assert_not_called()
    chat.remember_report.assert_not_called()


async def test_five_skills_share_pins_and_save_only_after_send(bot, monkeypatch):
    data, send = bot
    for query, label, tools in (
        ("What changed today?", "Daily research", ["get_changes", "rank_research"]),
        ("/weekly", "Weekly review", ["get_changes", "rank_research"]),
        ("/research NVDA", "Company research", ["get_companies", "get_timeline"]),
        ("Research theme memory", "Theme research", ["get_themes", "get_companies"]),
    ):
        chat.read_discovery.reset_mock()
        result = await send(query)
        assert label in result and "1. " in result
        calls = chat.read_discovery.await_args_list
        assert [call.args[1] for call in calls] == tools
        assert "read_pin" not in calls[0].args[2] and calls[1].args[2]["read_pin"] == PIN
        assert chat.remember_report.await_args.args[1:3] == (7, 31)
    req = chat.remember_report.await_args.args[3].model_copy(
        update={"skill": "research-followup", "references": ("order-0@1.qty",), "subject": None}
    )
    monkeypatch.setattr(chat, "resolve_reply", AsyncMock(return_value=req))
    answer = await send("evidence 1", reply=SimpleNamespace(message_id=31))
    assert "https://issuer.invalid/one" in answer
    args = chat.read_discovery.await_args.args[2]
    assert args["references"] == ["order-0@1.qty"] and args["mode"] == "exact"
    data["chat_graph"].ainvoke.assert_not_called()


async def test_no_implicit_fallback_or_second_send(bot, monkeypatch):
    data, send = bot
    cutoff = datetime(2026, 12, 29, 15, 45, tzinfo=UTC)
    monkeypatch.setattr(chat, "datetime", SimpleNamespace(now=lambda tz: cutoff))
    public = AsyncMock()
    monkeypatch.setattr(chat, "public_evidence", public)
    chat.read_discovery.side_effect = None
    chat.read_discovery.return_value = {
        "status": "partial",
        "gaps": ["no_roster", "incomplete_coverage"],
    }
    assert await send("What changed today?") == (
        "Daily research\nAs of 2026-12-29 15:45 UTC\n"
        "No verified issuer roster at this cutoff. No ranking was produced.\n"
        "Tap /evidence_today for today’s unverified market headlines and links."
    )
    assert chat.read_discovery.await_args.args[1] == "get_changes"
    assert chat.read_discovery.await_args.args[2]["start"] == "2026-12-29T05:00:00+00:00"
    chat.read_discovery.return_value = {"status": "denied"}
    chat.remember_report.side_effect = RuntimeError("private")
    assert "denied" in await send("/weekly")
    assert chat.read_discovery.await_count == 2 and chat.remember_report.await_count == 2
    public.assert_not_called()
    data["chat_graph"].ainvoke.assert_not_called()


async def test_daily_public_press_is_explicit_owner_only_and_uses_local_midnight(bot, monkeypatch):
    data, send = bot
    now = datetime(2026, 12, 29, 15, 45, tzinfo=UTC)
    monkeypatch.setattr(chat, "datetime", SimpleNamespace(now=lambda tz: now))
    lookup = AsyncMock(return_value=[dict(card(1), id="1", refs=["news:1"])])
    monkeypatch.setattr(chat, "public_evidence", lookup)
    assert not await send("/evidence_today", user=8)
    assert not await send("/evidence_today", kind="group")
    lookup.assert_not_called()
    for prompt in ("/evidence_today", "Show today's market headlines"):
        body = await send(prompt)
        assert "unverified headlines" in body and "Order 1" in body
        assert lookup.await_args.kwargs["since"] == now.replace(hour=5, minute=0)
        assert chat.remember_report.await_args.args[3].skill == "public-news"
    chat.read_discovery.assert_not_called()
    data["chat_graph"].ainvoke.assert_not_called()


async def test_main_agent_can_select_but_cannot_invent_a_subject(bot):
    data, send = bot
    model = MagicMock()
    choice = SimpleNamespace(content='{"skill":"company","subject":"NVDA"}')
    create = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=choice)]))
    model.with_options.return_value.chat.completions.create = create
    data["chat_graph"].main_agent.client = model
    assert "Company research" in await send("Can you pull the stored research for NVDA?")
    assert "tools" not in create.await_args.kwargs
    assert len(create.await_args.kwargs["messages"]) == 2
    choice.content = '{"skill":"company","subject":"MSFT"}'
    assert "Choose one" in await send("Can you pull the stored research for NVDA?")
    assert chat.read_discovery.await_count == 2
    await send("/research")
    assert create.await_count == 2


async def test_private_endpoint_never_reuses_v2_token(bot, monkeypatch):
    data, _ = bot
    settings = data["settings"]
    call = AsyncMock()
    monkeypatch.setattr(client, "_call", call)
    await client.read_discovery(settings, "get_events", {})
    assert call.await_args.args[:2] == ("http://127.0.0.1:8000/discovery/mcp", "a" * 40)
    settings.v2_mcp_token = settings.telegram_research_token
    with pytest.raises(ValueError):
        await client.read_discovery(settings, "get_events", {})
    assert call.await_count == 1


def test_page_references_match_numbering():
    now = datetime.now(UTC)
    req = chat.ReportRequest(skill="daily-research", start=now - chat.timedelta(hours=1), end=now)
    rows = [dict(card(n), title="x" * 2000) for n in range(3)]
    pages = list(
        chat._pages(req, Report("complete", "", "", [], items=rows[1:], corrections=rows[:1]))
    )
    assert len(pages) == 3
    for i, (body, report) in enumerate(pages):
        assert len(body) < 3900 and "1. " in body and report.corrections + report.items == [rows[i]]


async def test_selector_config_failure_is_visible_without_logging_secrets(bot, caplog):
    data, send = bot
    settings = data["settings"]
    settings.discovery_mode = "private"
    settings.openai_api_key = "fictional-secret"
    settings.discovery_ranking_launch_json = '{"secret":"fictional-secret"}'
    result = await send("What changed today?")
    assert "Daily research" in result and "Order 0" in result
    assert "invalid launch configuration" in caplog.text
    assert "fictional-secret" not in result + caplog.text
    assert chat.read_discovery.await_count == 2
