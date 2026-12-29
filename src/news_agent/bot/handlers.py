from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from news_agent.agent.router import COMMAND_INTENTS
from news_agent.bot.access import contains_secret_field, private_reader

TELEGRAM_SAFE_MESSAGE_LIMIT = 3900


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.effective_chat is None or update.message is None:
        return

    from news_agent.v2.telegram import handle_v2

    settings = context.application.bot_data["settings"]
    if not private_reader(settings, update.effective_chat, update.effective_user):
        return
    if contains_secret_field(update.message.text or ""):
        await update.message.reply_text("Configure credentials in the server environment.")
        return
    if update.effective_user.id == getattr(settings, "telegram_owner_user_id", 0):
        from news_agent.bot.research_chat import handle_research

        if await handle_research(update, context):
            return
    if await handle_v2(update, context):
        return
    if update.effective_user.id != getattr(settings, "telegram_owner_user_id", 0):
        return
    graph = context.application.bot_data["chat_graph"]
    result = await graph.ainvoke(
        {
            "telegram_user_id": update.effective_user.id,
            "chat_id": update.effective_chat.id,
            "message_text": update.message.text or "",
        }
    )
    response = result.get("final_response") or result.get(
        "response",
        "I could not generate a response.",
    )
    for chunk in split_telegram_message(response):
        await update.message.reply_text(chunk)


def register_handlers(application: Application) -> None:
    from news_agent.v2.feedback import handle_feedback
    from news_agent.v2.telegram import COMMANDS

    application.add_handler(CallbackQueryHandler(handle_feedback, pattern=r"^v2fb:"))
    for command in (*COMMAND_INTENTS, *sorted(COMMANDS)):
        application.add_handler(CommandHandler(command.removeprefix("/"), handle_message))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.add_handler(MessageHandler(filters.COMMAND, handle_message))


def split_telegram_message(text: str) -> list[str]:
    if len(text) <= TELEGRAM_SAFE_MESSAGE_LIMIT:
        return [text]

    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= TELEGRAM_SAFE_MESSAGE_LIMIT:
            chunks.append(remaining)
            break

        split_at = remaining.rfind("\n\n", 0, TELEGRAM_SAFE_MESSAGE_LIMIT)
        if split_at < TELEGRAM_SAFE_MESSAGE_LIMIT // 2:
            split_at = remaining.rfind("\n", 0, TELEGRAM_SAFE_MESSAGE_LIMIT)
        if split_at < TELEGRAM_SAFE_MESSAGE_LIMIT // 2:
            split_at = TELEGRAM_SAFE_MESSAGE_LIMIT

        chunk = remaining[:split_at].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[split_at:].strip()

    return chunks or [""]
