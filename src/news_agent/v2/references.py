"""Resolve an original confirmed Telegram message inside its destination chat."""

from sqlalchemy import select

from news_agent.alerts.storage import MarketAlertDelivery
from news_agent.storage.models import RuntimeRun


async def lookup_reply(factory, chat_id: int, message_id: int) -> dict | None:
    if chat_id <= 0 or message_id <= 0:
        return None
    async with factory() as session:
        alert = await session.scalar(
            select(MarketAlertDelivery).where(
                MarketAlertDelivery.destination == chat_id,
                MarketAlertDelivery.status == "delivered",
                MarketAlertDelivery.message_ids.contains([message_id]),
            )
        )
        if alert:
            return {
                "alert_id": alert.id,
                "text": alert.message_text,
                "event_ids": [],
                "run_id": None,
            }
        metadata = await session.scalar(
            select(RuntimeRun.run_metadata).where(
                RuntimeRun.workflow == "daily_research_report",
                RuntimeRun.chat_id == chat_id,
                RuntimeRun.run_metadata["message_ids"].contains([message_id]),
            )
        )
        if not metadata or metadata.get("target_chat_id") != chat_id:
            return None
        index = metadata["message_ids"].index(message_id)
        chunks = metadata.get("v2_chunks", [])
        run_id = metadata.get("v2_context", {}).get("run_id")
        if not run_id or index >= len(chunks) or index >= metadata["chunks_sent"]:
            return None
        context = metadata["v2_context"]
        return {
            "alert_id": None,
            "run_id": run_id,
            "event_ids": chunks[index]["event_ids"],
            "revisions": context.get("revisions", {}),
            "tickers": context.get("tickers", {}),
        }
