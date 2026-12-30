import asyncio
import logging
import signal
import sys

from telegram.ext import Application

from news_agent.app.supervisor import build_supervisor_graph
from news_agent.bot.handlers import register_handlers
from news_agent.bot.research_chat import install_menu
from news_agent.logging import configure_logging
from news_agent.settings import get_settings
from news_agent.storage.database import create_session_factory
from news_agent.v2.headlines import initialize_registry

logger = logging.getLogger(__name__)


async def run_bot() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)

    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is required")

    session_factory = create_session_factory(settings)
    await initialize_registry(session_factory)
    chat_graph = build_supervisor_graph(session_factory, settings)

    application = Application.builder().token(settings.telegram_bot_token).build()
    application.bot_data["chat_graph"] = chat_graph
    application.bot_data["settings"] = settings
    application.bot_data["session_factory"] = session_factory
    register_handlers(application)

    logger.info("starting news agent bot")
    await application.initialize()
    await install_menu(application.bot, settings)
    await application.start()
    await application.updater.start_polling()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    if sys.platform != "win32":
        loop.add_signal_handler(signal.SIGTERM, stop.set)
    try:
        await stop.wait()
    finally:
        await application.updater.stop()
        await application.stop()
        await application.shutdown()


def main() -> None:
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
