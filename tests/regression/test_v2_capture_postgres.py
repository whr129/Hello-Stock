"""Capture/retrieval contracts against the explicit disposable PostgreSQL database."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.storage.models import Source
from news_agent.v2.capture import capture_item
from news_agent.v2.discovery import hybrid_search
from news_agent.v2.models import EventEvidence, EventRevision, MarketObservation

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.asyncio
async def test_corrections_idempotency_and_as_of_retrieval(sessions):  # noqa: F811
    now = datetime.now(UTC)
    async with sessions.begin() as session:
        source = Source(
            name="capture-" + uuid4().hex,
            url="https://example.com/feed/" + uuid4().hex,
            external_account="synthetic",
            fetch_mode="poll",
            provider="rss",
            category="markets",
            enabled=True,
        )
        session.add(source)
        await session.flush()
        kwargs = dict(
            url="https://example.com/" + uuid4().hex,
            title="Memory bandwidth breakthrough " + uuid4().hex,
            text="Initial evidence",
            published_at=now - timedelta(hours=1),
            metadata={},
        )
        first = await capture_item(session, source, **kwargs, observed_at=now)
        assert (await capture_item(session, source, **kwargs, observed_at=now)).id == first.id
        kwargs["text"] = "Corrected evidence"
        second = await capture_item(
            session, source, **kwargs, observed_at=now + timedelta(minutes=1)
        )
        assert second.revision == 2
        assert first.excerpt == "Initial evidence"
        earlier = await hybrid_search(session, "bandwidth", cutoff=now)
        later = await hybrid_search(session, "bandwidth", cutoff=now + timedelta(minutes=2))
        assert first.id in [row.id for row in earlier]
        assert second.id not in [row.id for row in earlier]
        assert second.id in [row.id for row in later]
        assert first.id not in [row.id for row in later]
        events = list(
            await session.scalars(
                select(EventRevision)
                .join(EventEvidence)
                .where(EventEvidence.observation_id == second.id)
            )
        )
        assert events[0].revision == 2
        assert (await session.get(MarketObservation, first.id)).fingerprint != second.fingerprint
