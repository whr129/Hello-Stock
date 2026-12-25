from types import SimpleNamespace

from telegram.ext import CommandHandler, MessageHandler, filters

from news_agent.bot.handlers import (
    TELEGRAM_SAFE_MESSAGE_LIMIT,
    handle_message,
    register_handlers,
    split_telegram_message,
)


def test_split_telegram_message_chunks_long_message_under_safe_limit() -> None:
    text = "\n\n".join(f"Section {index}\n" + ("x" * 300) for index in range(30))

    chunks = split_telegram_message(text)

    assert len(chunks) > 1
    assert split_telegram_message(chunks[0]) == [chunks[0]]
    assert all(0 < len(chunk) <= TELEGRAM_SAFE_MESSAGE_LIMIT for chunk in chunks)
    assert "".join("".join(chunks).split()) == "".join(text.split())


def test_register_handlers_catches_unknown_commands() -> None:
    handlers: list[object] = []
    register_handlers(SimpleNamespace(add_handler=handlers.append))

    command_handlers = [h for h in handlers if isinstance(h, CommandHandler)]
    research = next(handler for handler in command_handlers if "research" in handler.commands)
    assert research.callback is handle_message
    catch_all = handlers[-1]
    assert isinstance(catch_all, MessageHandler)
    assert catch_all.filters is filters.COMMAND
    assert catch_all.callback is handle_message


async def test_only_private_owner_can_invoke_supervisor(monkeypatch):
    from unittest.mock import AsyncMock

    from news_agent.settings import Settings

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
    reader.assert_awaited_once()
    graph.ainvoke.assert_not_awaited()
    await send(42, 42, "/runtime")
    graph.ainvoke.assert_awaited_once()
