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
