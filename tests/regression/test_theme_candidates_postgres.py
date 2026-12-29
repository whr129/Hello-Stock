"""Real PostgreSQL checks for the hourly, private news candidate worker."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.storage.models import Source
from news_agent.v2.capture import capture_item
from news_agent.v2.discovery import discover_themes
from news_agent.v2.models import MarketObservation, Theme

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_hybrid_candidate_sweep_preserves_revisions_and_never_promotes(
    sessions,  # noqa: F811
):
    now = datetime.now(UTC)
    tag = uuid4().hex
    async with sessions() as session:

        async def add(i, title, body, **meta):
            url = f"https://feed{i}.example/{tag}"
            source = Source(
                name=f"Fixture {i}",
                url=url,
                external_account=url,
                config={"discovery_enabled": True},
                enabled=True,
            )
            session.add(source)
            await session.flush()
            row = await capture_item(
                session,
                source,
                url=url,
                title=title,
                text=body,
                eligible=False,
                published_at=now - timedelta(hours=1),
                observed_at=now,
                metadata=meta,
            )
            return source, row

        body = "Orion shipped the first batch of high bandwidth memory chips to its buyer today."
        _, first = await add(1, "Orion ships HBM", body)
        _, copy = await add(2, "Orion ships HBM", body)
        third, mirrored = await add(3, "Orion ships HBM today", body)
        await add(4, "Sirius ships DRAM", "Sirius shipped DRAM chips to a second data centre.")
        assert await discover_themes(session, now=now) == {"candidates": 0}
        stats = await discover_themes(session, now=now, mode="observe")
        assert stats["candidates"] == 0
        assert stats["exact_copies"] == 1 and stats["hybrid_copies"] == 1
        assert stats["local_vectors"] == 4
        assert await session.get(MarketObservation, copy.id)

        # Identical vectors alone must never collapse different developments.
        _, fifth = await add(5, "Polaris ships NAND", "Polaris shipped NAND to another buyer.")
        for row in (first, fifth):
            row.embedding = [1.0] * 1536
            row.embedding_model = "fixture"
            row.metadata_json = {**row.metadata_json, "embedding_at": now.isoformat()}
        await session.flush()
        stats = await discover_themes(session, now=now, mode="observe")
        assert stats["dense_vectors"] == 2 and stats["hybrid_copies"] == 1
        candidate = (
            await session.scalars(
                select(Theme).where(Theme.name == "memory chips shipment", Theme.known_at == now)
            )
        ).one()
        assert candidate.status == "candidate"
        refs = candidate.definition.split("IDs: ")[1].split(", ")
        assert str(first.id) in refs and str(mirrored.id) not in refs and str(fifth.id) in refs
        assert (await discover_themes(session, now=now, mode="publish"))["candidates"] == 0
        third.enabled = False
        fifth.metadata_json = {**fifth.metadata_json, "withdrawn": True}
        first.metadata_json = {
            **first.metadata_json,
            "embedding_at": (now + timedelta(1)).isoformat(),
        }
        await session.flush()
        stats = await discover_themes(session, now=now, mode="observe")
        assert stats["observations"] == 3 and stats["dense_vectors"] == 0
        assert stats["candidates"] == 0
