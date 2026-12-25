"""Issuer collection against a disposable database, with every HTTP request replaced."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.v2 import issuer_feeds
from news_agent.v2.eligibility import review_eligibility
from news_agent.v2.models import (
    EventEvidence,
    EventIssuer,
    EventRevision,
    MarketObservation,
    SourceCursor,
)
from news_agent.v2.pilot_sources import ISSUER_FEEDS
from news_agent.v2.projection import covered_issuers

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.parametrize("initial_age_hours", [1, 72, 73])
async def test_issuer_correction_after_freshness_window(
    sessions,  # noqa: F811
    monkeypatch,
    initial_age_hours,
):
    now = datetime.now(UTC)
    published = now - timedelta(hours=75)
    owner = SimpleNamespace(name="AMD", ticker="AMD", aliases=[], issuer_id=ISSUER_FEEDS["AMD"][2])

    async def members(session, cutoff):
        return [owner]

    monkeypatch.setattr("news_agent.v2.universe.members_as_of", members)
    original = "Revenue increased by eleven percent."
    item = {
        "url": "https://ir.amd.com/news-events/press-releases/detail/111/" + uuid4().hex,
        "title": "Synthetic release",
        "text": original,
        "published_at": published,
    }
    batch = {"items": [item], "sampled_pages": 1, "page_errors": 0}
    monkeypatch.setattr(issuer_feeds, "fetch_releases", lambda *a, **k: batch)
    async with sessions() as session:
        await issuer_feeds.collect_issuer_feeds(
            session, tickers=["AMD"], now=published + timedelta(hours=initial_age_hours)
        )
        item["text"] = "Correction: revenue decreased by thirty percent."
        for _ in range(2):
            await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        source = await issuer_feeds.issuer_source(session, "AMD")
        first, corrected = await session.scalars(
            select(MarketObservation)
            .where(MarketObservation.url == item["url"])
            .order_by(MarketObservation.revision)
        )
        assert (first.excerpt, corrected.excerpt) == (original, item["text"])
        assert corrected.revision == 2 and corrected.observed_at == now
        assert corrected.published_at == published and not corrected.eligible
        events = list(
            await session.scalars(
                select(EventRevision)
                .join(EventEvidence)
                .where(EventEvidence.observation_id == corrected.id)
            )
        )
        if initial_age_hours > 72:
            assert first.metadata_json["historical_partial"]
            assert corrected.metadata_json["historical_partial"] and not events
        else:
            (event,) = events
            assert event.revision == 2 and event.payload["change"] == "corrected"
            assert not corrected.metadata_json["historical_partial"]
            eligibility = review_eligibility(
                source,
                corrected,
                member_issuer_ids={owner.issuer_id},
                direct_issuer_ids={owner.issuer_id},
                now=now,
            )
            assert not eligibility.eligible and eligibility.reason == "stale_issuer_release"


async def test_skipped_dated_release_blocks_coverage_until_clean_poll(
    sessions,  # noqa: F811
    monkeypatch,
):
    now = datetime(2026, 1, 5, 17, tzinfo=UTC)
    feed = b"""<rss version="2.0"><channel><title>Test</title>
    <item><title>Newest announcement</title>
    <link>https://ir.amd.com/news-events/press-releases/detail/112/new</link>
    <pubDate>Mon, 05 Jan 2026 16:00:00 GMT</pubDate></item>
    <item><title>Older announcement</title>
    <link>https://ir.amd.com/news-events/press-releases/detail/111/old</link>
    <pubDate>Mon, 05 Jan 2026 14:00:00 GMT</pubDate>
    <description>Synthetic details for the older announcement.</description></item>
    </channel></rss>"""
    url, _, issuer = ISSUER_FEEDS["AMD"]
    page = b"<html><p>No usable release text</p></html>"
    monkeypatch.setattr(
        issuer_feeds, "_fetch", lambda client, target, limit: feed if target == url else page
    )
    member = SimpleNamespace(issuer_id=issuer, ticker="AMD", aliases=[])
    async with sessions() as session:
        counts = await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        source = await issuer_feeds.issuer_source(session, "AMD")
        assert counts["AMD"]["observations_processed"] == counts["AMD"]["missed_releases"] == 1
        assert counts["AMD"]["skipped"] == {"missing_text": 1}
        assert source.last_success_at == now and source.last_error
        assert not covered_issuers([source], [member], now, now)
        watermark = f"capture:source:{source.id}"
        assert await session.get(SourceCursor, watermark) is None

        page = (
            b'<article class="full-news-article"><p>Recovered AMD earnings summary.</p></article>'
        )
        retry = now + timedelta(hours=1)
        counts = await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=retry)
        assert counts["AMD"]["observations_processed"] == 2
        assert counts["AMD"]["missed_releases"] == 0 and not source.last_error
        assert covered_issuers([source], [member], retry, now) == {issuer}
        assert await session.get(SourceCursor, watermark)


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
