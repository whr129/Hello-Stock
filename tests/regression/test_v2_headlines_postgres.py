"""Configured headline discovery with a fake remote feed and disposable PostgreSQL."""

from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.settings import Settings
from news_agent.storage.models import Source
from news_agent.v2 import headlines
from news_agent.v2.health import health_report
from news_agent.v2.models import EventEvidence, MarketObservation, SourceCursor

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_discovery_capture_retries_and_ownership(sessions, monkeypatch):  # noqa: F811
    now = datetime.now(UTC)
    async with sessions.begin() as session:
        await session.execute(
            delete(SourceCursor).where(SourceCursor.source_identity == headlines.IDENTITY)
        )
    assert await headlines.collect_headlines(sessions, now=now) == {"configured": 0, "failed": 0}
    scope = {
        "members": [
            {
                "issuer_id": "test-discovery-" + uuid4().hex,
                "ticker": "TEST",
                "name": "Synthetic Corporation",
                "aliases": [],
                "news_names": [],
            }
        ]
    }
    async with sessions.begin() as session:
        await headlines.configure_scope(session, scope)
    title = "Synthetic Corporation announces product " + uuid4().hex
    url = "https://example.com/" + uuid4().hex
    entry = {"title": title, "link": url}
    calls = []
    stamp = now - timedelta(minutes=1)

    def fetch():
        calls.append(1)
        return stamp, [entry, entry]

    monkeypatch.setattr(headlines, "fetch_headlines", fetch)
    first = await headlines.collect_headlines(sessions, now=now)
    assert first["saved"] == 1 and first["failed"] == 0
    assert (await headlines.collect_headlines(sessions, now=now))["waiting"] == 1
    assert len(calls) == 1
    stamp = now + timedelta(minutes=15)
    second = await headlines.collect_headlines(sessions, now=stamp)
    assert second["saved"] == 0 and second["duplicates"] == 1
    health = await health_report(sessions, Settings(_env_file=None), now=stamp)
    assert health["headline_discovery"] == {
        "companies": 1,
        "latest_feed_time": stamp.isoformat(),
        "headlines_24h": 1,
        "mentioned_24h": 1,
    }
    assert "headline_discovery_stale" not in health["gaps"]
    async with sessions() as session:
        rows = list(
            await session.scalars(select(MarketObservation).where(MarketObservation.url == url))
        )
        assert len(rows) == 1
        row = rows[0]
        assert row.published_at is None and row.eligible is False
        assert row.article_id is None and row.embedding is None and row.excerpt is None
        assert row.metadata_json["discovery_only"] is True
        assert row.metadata_json["tickers"] == ["TEST"]
        assert (
            await session.scalar(
                select(func.count())
                .select_from(EventEvidence)
                .where(
                    EventEvidence.observation_id == row.id,
                )
            )
            == 0
        )

    def denied():
        raise HTTPError("https://private.invalid/token", 403, "private", {}, None)

    monkeypatch.setattr(headlines, "fetch_headlines", denied)
    failure = await headlines.collect_headlines(sessions, now=now + timedelta(minutes=30))
    assert failure["failed"] == 1 and "private" not in str(failure)
    health = await health_report(sessions, Settings(_env_file=None), now=now + timedelta(hours=2))
    assert "headline_discovery_stale" in health["gaps"]
    assert (await headlines.collect_headlines(sessions, now=now + timedelta(hours=2)))[
        "waiting"
    ] == 1
    async with sessions.begin() as session:
        source = await session.scalar(select(Source).where(Source.url == headlines.GAL))
        assert source.poll_health["error"] == "http_403"
        assert "private" not in str(source.poll_health)
        assert health["collection_current"]["cooldown_sources"] >= 1
    stamp = now + timedelta(hours=25)
    monkeypatch.setattr(headlines, "fetch_headlines", fetch)
    assert (await headlines.collect_headlines(sessions, now=stamp))["failed"] == 0
    async with sessions.begin() as session:
        source = await session.scalar(select(Source).where(Source.url == headlines.GAL))
        assert source.poll_health["events"][-1]["error"] is None
        assert source.last_error is None
        source.enabled = False
    async with sessions.begin() as session:
        with pytest.raises(ValueError, match="disabled"):
            await headlines.configure_scope(session, scope)
    assert (await headlines.collect_headlines(sessions, now=now))["source_unavailable"] == 1
    # Leave the fixed test source usable for later independent suite runs.
    async with sessions.begin() as session:
        source = await session.scalar(select(Source).where(Source.url == headlines.GAL))
        source.enabled = True
        source.poll_health = None
