"""Loop through the Telegram host, authenticated MCP HTTP and restricted PostgreSQL views."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx2
import pytest
from test_alert_storage_postgres import URL, sessions  # noqa: F401
from test_discovery_reader_postgres import cover_through, reader, restricted
from test_discovery_walkthrough_postgres import approve, conn, day  # noqa: F401

from news_agent.agent.main_agent import MainAgent
from news_agent.bot import research_chat
from news_agent.bot.handlers import handle_message
from news_agent.discovery.mcp_server import build_app
from news_agent.settings import Settings

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.parametrize("lag_minutes", [0, 5, 16])
async def test_requested_report_and_confirmed_reply_reopen_exact_evidence(
    conn,  # noqa: F811
    sessions,  # noqa: F811
    monkeypatch,
    lag_minutes,
):
    approve(conn)
    covered = day(10).replace(minute=10)
    now = covered + timedelta(minutes=lag_minutes)
    cover_through(conn, covered)
    monkeypatch.setattr(research_chat, "datetime", SimpleNamespace(now=lambda tz: now))
    restricted(conn)
    lookup = reader(conn)
    calls = []

    async def raw(tool, args):
        calls.append((tool, args))
        return lookup(tool, **args)

    app = build_app(raw, ("d" * 40,))
    monkeypatch.setattr(httpx2, "AsyncHTTPTransport", lambda **kw: httpx2.ASGITransport(app=app))
    owner = uuid4().int % 1_000_000_000 + 1
    settings = Settings(
        _env_file=None,
        telegram_owner_user_id=owner,
        telegram_research_token="d" * 40,
        daily_research_report_timezone="America/Toronto",
        openai_api_key="",
    )
    agent = MainAgent(settings)
    data = {
        "settings": settings,
        "chat_graph": SimpleNamespace(main_agent=agent, harness=None),
        "session_factory": sessions,
    }
    context = SimpleNamespace(application=SimpleNamespace(bot_data=data))

    async def submit(prompt, sent, reply=None):
        msg = SimpleNamespace(
            text=prompt,
            reply_to_message=reply,
            reply_text=AsyncMock(return_value=SimpleNamespace(message_id=sent)),
        )
        await handle_message(
            SimpleNamespace(
                effective_user=SimpleNamespace(id=owner),
                effective_chat=SimpleNamespace(id=owner, type="private"),
                message=msg,
            ),
            context,
        )
        msg.reply_text.assert_awaited_once()
        return msg.reply_text.await_args.args[0]

    async with app.router.lifespan_context(app):
        body = await submit("What changed today?", 42)
        assert calls[0][0] == "get_changes" and calls[0][1]["mode"] == "corrections"
        assert calls[0][1]["start"] == now.replace(hour=4, minute=0).isoformat()
        assert calls[0][1]["end"] == now.isoformat()
        if lag_minutes > 15:
            assert "incomplete" in body and len(calls) == 1
            return
        assert "1. " in body and "Daily research" in body, body
        assert ("Ranking through 16:10 UTC" in body) == bool(lag_minutes)
        assert calls[1][0] == "rank_research" and calls[1][1]["read_pin"]
        assert calls[1][1]["end"] == covered.isoformat()
        assert calls[1][1]["as_of"] == now.isoformat()
        detail = await submit("evidence 1", 43, SimpleNamespace(message_id=42))
        assert "https://" in detail and "Research follow-up" in detail, detail
        assert calls[-1][0] == "search_evidence" and calls[-1][1]["mode"] == "exact"
        assert calls[-1][1]["as_of"] == now.isoformat()
