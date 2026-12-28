"""Private delivery rehearsal under concurrent claims on the disposable CI database."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from test_alert_storage_postgres import URL, safe_url

from news_agent.discovery.approval import Theme, Transition
from news_agent.discovery.delivery import PrivateInbox


@pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
async def test_discovery_outbox_claim_once_and_lose_ack() -> None:
    engine = create_async_engine(safe_url())
    owner = uuid4().int % (2**52) + 1
    inbox = PrivateInbox(owner)
    now = datetime(2026, 5, 10, tzinfo=UTC)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                inbox.configure, sender=owner, chat=owner, enabled=frozenset({"approval"})
            )
            theme = Theme("capacity", 1, "approved", "fixture", ("A", "B", "C"))
            await conn.run_sync(
                inbox.notice,
                Transition(theme, "approved", True),
                now=now,
                expires=now + timedelta(days=1),
            )

        async def compete():
            async with engine.begin() as conn:
                return await conn.run_sync(inbox.claim, now, revalidate=lambda _: True)

        first, other = await asyncio.gather(compete(), compete())
        assert (first is None) != (other is None)
        assert await compete() is None
        async with engine.begin() as conn:
            assert await conn.run_sync(inbox.reconcile, first or other, now=now, message=55)
            assert not await conn.run_sync(inbox.reconcile, first or other, now=now, message=56)
    finally:
        await engine.dispose()
