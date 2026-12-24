"""Issuer collection against a disposable database, with every HTTP request replaced."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.v2 import issuer_feeds
from news_agent.v2.models import EventEvidence, EventIssuer, MarketObservation
from news_agent.v2.pilot_sources import ISSUER_FEEDS

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.asyncio
async def test_issuer_collection_idempotency_owner_history_and_source_health(sessions, monkeypatch):  # noqa: F811
    now = datetime.now(UTC)
    owner = SimpleNamespace(name="AMD", ticker="AMD", aliases=[], issuer_id=ISSUER_FEEDS["AMD"][2])
    other = SimpleNamespace(name="Other Company", ticker="OTHER", aliases=[], issuer_id="other")

    async def members(session, cutoff):
        return [owner, other]

    monkeypatch.setattr("news_agent.v2.universe.members_as_of", members)
    title = "AMD reports revenue alongside Other Company $OTHER " + uuid4().hex
    item = {
        "url": "https://ir.amd.com/news-events/press-releases/detail/111/" + uuid4().hex,
        "title": title,
        "text": "Revenue increased by ten percent this quarter.",
        "published_at": now - timedelta(hours=1),
    }
    batch = {"items": [item], "sampled_pages": 1, "page_errors": 0}
    monkeypatch.setattr(issuer_feeds, "fetch_releases", lambda *a, **k: batch)
    async with sessions() as session:
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        observations = list(
            await session.scalars(
                select(MarketObservation).where(
                    MarketObservation.url == item["url"],
                )
            )
        )
        assert len(observations) == 1
        assert observations[0].article_id is None and observations[0].embedding is None
        links = list(
            await session.scalars(
                select(EventIssuer).where(
                    EventIssuer.observation_id == observations[0].id,
                )
            )
        )
        assert [link.issuer_id for link in links] == [owner.issuer_id]
        item["text"] = "Corrected revenue increased by eleven percent this quarter."
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        assert (
            await session.scalar(
                select(func.count())
                .select_from(MarketObservation)
                .where(
                    MarketObservation.url == item["url"],
                )
            )
            == 2
        )
        assert observations[0].excerpt == "Revenue increased by ten percent this quarter."
        item["url"] += "-old"
        item["published_at"] = now - timedelta(days=90)
        batch["page_errors"] = 1
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        old = await session.scalar(
            select(MarketObservation).where(
                MarketObservation.url == item["url"],
            )
        )
        assert old.metadata_json["historical_partial"] is True
        assert not list(
            await session.scalars(
                select(EventEvidence).where(
                    EventEvidence.observation_id == old.id,
                )
            )
        )
        source = await issuer_feeds.issuer_source(session, "AMD")
        assert source.config["alert_enabled"] is False
        assert source.last_success_at == now and source.last_error
        await session.rollback()


@pytest.mark.asyncio
async def test_pre_roster_release_cannot_gain_attribution_after_activation(sessions, monkeypatch):  # noqa: F811
    now = datetime.now(UTC)
    active_at = now + timedelta(minutes=1)
    owner = SimpleNamespace(name="AMD", ticker="AMD", aliases=[], issuer_id=ISSUER_FEEDS["AMD"][2])

    async def members(session, cutoff):
        return [owner] if cutoff >= active_at else []

    monkeypatch.setattr("news_agent.v2.universe.members_as_of", members)
    item = {
        "url": "https://ir.amd.com/news-events/press-releases/detail/111/" + uuid4().hex,
        "title": "AMD results " + uuid4().hex,
        "text": "Revenue increased by ten percent this quarter.",
        "published_at": now - timedelta(hours=1),
    }
    batch = {"items": [item], "sampled_pages": 0, "page_errors": 0}
    monkeypatch.setattr(issuer_feeds, "fetch_releases", lambda *a, **k: batch)
    async with sessions() as session:
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        session.info.pop("capture_members", None)
        item["text"] = "Corrected revenue increased by eleven percent this quarter."
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=active_at)
        ids = select(MarketObservation.id).where(MarketObservation.url == item["url"])
        assert not list(
            await session.scalars(
                select(EventIssuer).where(
                    EventIssuer.observation_id.in_(ids),
                )
            )
        )
        await session.rollback()
