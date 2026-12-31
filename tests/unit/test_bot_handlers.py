from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.bot.handlers import (
    handle_message,
)
from news_agent.settings import Settings


async def test_only_private_owner_can_invoke_supervisor(monkeypatch):
    graph = SimpleNamespace(ainvoke=AsyncMock(return_value={"response": "OK"}))
    settings = Settings(
        _env_file=None, telegram_owner_user_id=42, daily_research_report_chat_id=43
    )
    data = {"chat_graph": graph, "settings": settings}
    context = SimpleNamespace(application=SimpleNamespace(bot_data=data))
    reader = AsyncMock(return_value=False)
    monkeypatch.setattr("news_agent.v2.telegram.handle_v2", reader)

    async def send(user, chat, text, kind="private"):
        message = SimpleNamespace(text=text, reply_text=AsyncMock())
        await handle_message(
            SimpleNamespace(
                effective_user=SimpleNamespace(id=user),
                effective_chat=SimpleNamespace(id=chat, type=kind),
                message=message,
            ),
            context,
        )
        return message

    await send(44, 44, "/runtime")
    await send(42, -42, "/sources", "group")
    await send(42, 43, "/memory")
    blocked = await send(42, 42, "/sourceconfig@bot 3 API_KEY synthetic")
    assert "synthetic" not in blocked.reply_text.await_args.args[0]
    reader.assert_not_awaited()
    await send(43, 43, "/runtime")
    reader.assert_not_awaited()
    graph.ainvoke.assert_not_awaited()
    await send(42, 42, "/runtime")
    reader.assert_awaited_once()
    graph.ainvoke.assert_awaited_once()


@pytest.mark.parametrize(
    "daily,market,runtime,can_read",
    [(42, 0, 0, True), (42, 43, 0, False)],
)
async def test_ownerless_destinations_never_grant_supervisor(
    monkeypatch, daily, market, runtime, can_read
):
    settings = Settings(
        _env_file=None,
        telegram_owner_user_id=0,
        daily_research_report_chat_id=daily,
        market_alert_chat_id=market,
        runtime_alert_telegram_chat_id=runtime,
    )
    graph = SimpleNamespace(ainvoke=AsyncMock())
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"chat_graph": graph, "settings": settings})
    )
    reader = AsyncMock(return_value=False)
    monkeypatch.setattr("news_agent.v2.telegram.handle_v2", reader)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        effective_chat=SimpleNamespace(id=42, type="private"),
        message=SimpleNamespace(text="/memory", reply_text=AsyncMock()),
    )
    await handle_message(update, context)
    assert reader.await_count == int(can_read)
    graph.ainvoke.assert_not_awaited()
    update.message.reply_text.assert_not_awaited()
