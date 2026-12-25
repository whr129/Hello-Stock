"""Alerts may reuse an explicitly configured private report destination."""

from typing import Any

from news_agent.bot.access import private_target_allowed
from news_agent.settings import Settings


async def resolve_alert_destination(factory: Any, settings: Settings) -> int:
    configured = settings.market_alert_chat_id or settings.daily_research_report_chat_id
    return configured if private_target_allowed(settings, configured) else 0
