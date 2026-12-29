"""Loop through the Telegram host, authenticated MCP HTTP and restricted PostgreSQL views."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx2
import pytest
from test_alert_storage_postgres import URL, sessions  # noqa: F401
from test_discovery_reader_postgres import cover_through, reader, restricted
from test_discovery_walkthrough_postgres import approve, conn, day  # noqa: F401

from news_agent.bot.handlers import handle_message
from news_agent.discovery.mcp_server import build_app
from news_agent.discovery.reports import ReportRequest
from news_agent.settings import Settings

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_requested_report_and_confirmed_reply_reopen_exact_evidence(
    conn,  # noqa: F811
    sessions,  # noqa: F811
    monkeypatch,
):
    approve(conn)
    cover_through(conn, day(11))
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
        _env_file=None, telegram_owner_user_id=owner, telegram_research_token="d" * 40
    )
    request = ReportRequest(skill="daily-research", start=day(5), end=day(11))
    agent = SimpleNamespace(select_research=AsyncMock(return_value=request))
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
        body = await submit("/research", 42)
        assert "1. " in body and "Daily research" in body, body
        assert calls[1][1]["read_pin"]
        detail = await submit("evidence 1", 43, SimpleNamespace(message_id=42))
        assert "https://" in detail and "Research follow-up" in detail, detail
        assert calls[-1][0] == "search_evidence" and calls[-1][1]["mode"] == "exact"
        assert calls[0][1]["as_of"] == calls[-1][1]["as_of"]
        agent.select_research.assert_awaited_once()
