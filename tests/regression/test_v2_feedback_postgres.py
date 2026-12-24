"""Database-backed feedback idempotency and authentication on disposable data."""

import asyncio

import pytest
from sqlalchemy import func, select
from test_alert_storage_postgres import URL, queue, sessions  # noqa: F401

from news_agent.alerts.storage import MarketAlertDelivery
from news_agent.v2.feedback import AlertFeedback, record_feedback

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.asyncio
async def test_duplicate_callbacks_and_wrong_user_cannot_create_ratings(sessions):  # noqa: F811
    await queue(sessions)
    async with sessions.begin() as session:
        delivery = await session.scalar(select(MarketAlertDelivery))
        delivery.status = "delivered"
        delivery.message_ids = [71, 72]
        delivery.chunks_sent = 2
        delivery_id = delivery.id

    async def rate(user=123, message=71):
        async with sessions.begin() as session:
            return await record_feedback(
                session,
                delivery_id=delivery_id,
                user_id=user,
                chat_id=123,
                message_id=message,
                chat_type="private",
                rating="useful",
            )

    assert sorted(await asyncio.gather(rate(), rate())) == ["already_saved", "saved"]
    assert await rate(user=456) == "unavailable"
    assert await rate(message=999) == "unavailable"
    async with sessions.begin() as session:
        assert await session.scalar(select(func.count()).select_from(AlertFeedback)) == 1
