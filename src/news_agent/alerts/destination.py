"""Alerts may reuse an explicitly configured private report destination."""

from typing import Any

from news_agent.settings import Settings


async def resolve_alert_destination(factory: Any, settings: Settings) -> int:
    configured = settings.market_alert_chat_id or settings.daily_research_report_chat_id
    return configured if configured > 0 else 0
