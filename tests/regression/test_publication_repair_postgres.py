"""Historical publication repair uses the disposable PostgreSQL database only."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.ingestion.feeds import BIS_FEEDS, H15_FEED
from news_agent.ingestion.publication_repair import repair_publication_dates
from news_agent.storage.models import Article, Source
from news_agent.storage.repositories import ArticleRepository
from news_agent.v2.capture import capture_article
from news_agent.v2.models import MarketObservation

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_repair_is_previewed_idempotent_and_never_changes_old_observations(
    sessions, monkeypatch,  # noqa: F811
):
    stamp = datetime(2026, 11, 12, 22, 7, tzinfo=UTC)
    items = {}
    article_ids, observation_ids, source_ids = [], [], []
    async with sessions.begin() as session:
        for feed in (H15_FEED, sorted(BIS_FEEDS)[0]):
            source = await session.scalar(select(Source).where(Source.url == feed))
            if source is None:
                source = Source(name="Public timestamp fixture", url=feed, external_account=feed,
                                provider="rss", enabled=True, config={})
                session.add(source)
                await session.flush()
            source.poll_health = {}
            source_ids.append(source.id)
            url = "https://example.com/" + uuid4().hex
            article, _ = await ArticleRepository(session).upsert_article(
                source_id=source.id, url=url, title="Original publication", content_hash="original",
                extracted_text="Original body", category="macro", published_at=None,
                author="Original author", related_tickers=["TEST"],
            )
            original = await capture_article(session, article, source)
            article_ids.append(article.id)
            observation_ids.append(original.id)
            raw = {"publication_time_precision": "instant", "publication_time_source": "dc:date"}
            if feed != H15_FEED:
                raw = {"publication_time_precision": "date", "publication_date": "2026-11-12",
                       "publication_time_source": "cb:publicationDate"}
            items[feed] = [SimpleNamespace(
                url=url, title=article.title, body_text=article.extracted_text,
                published_at=stamp if feed == H15_FEED else None,
                metadata={}, raw_payload=raw, external_id=url,
            )]
    monkeypatch.setattr(
        "news_agent.ingestion.publication_repair.RSSIngestProvider.fetch_items",
        lambda self, source, timeout: items[source.url],
    )
    preview = await repair_publication_dates(sessions)
    assert preview["recoverable"] == 2 and preview["repaired"] == 0
    async with sessions.begin() as session:
        article = await session.get(Article, article_ids[0])
        assert article.published_at is None and article.revision == 1
        source = await session.get(Source, source_ids[0])
        source.poll_health = {"retry_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
    preview = await repair_publication_dates(sessions)
    assert preview["recoverable"] == 1 and preview["paused_sources"] == 1
    async with sessions.begin() as session:
        (await session.get(Source, source_ids[0])).poll_health = {}
    result = await repair_publication_dates(sessions, apply=True)
    assert result["repaired"] == 2
    async with sessions() as session:
        article = await session.get(Article, article_ids[0])
        assert article.published_at == stamp and article.revision == 2
        assert article.provider_metadata["publication_time_recovered"] is True
        assert article.author == "Original author" and article.related_tickers == ["TEST"]
        for original_id in observation_ids:
            original = await session.get(MarketObservation, original_id)
            assert original.published_at is None and original.revision == 1
            latest = await session.scalar(select(MarketObservation).where(
                MarketObservation.source_id == original.source_id,
                MarketObservation.provider_key == original.provider_key,
            ).order_by(MarketObservation.revision.desc()))
            assert latest.revision == 2 and not latest.eligible
            assert latest.metadata_json["historical_partial"] is True
    assert (await repair_publication_dates(sessions, apply=True))["repaired"] == 0
