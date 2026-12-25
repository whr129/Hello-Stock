"""Capture/retrieval contracts against the explicit disposable PostgreSQL database."""

from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_alert_storage_postgres import URL, sessions  # noqa: F401
from test_market_alert_flow_postgres import flow  # noqa: F401

from news_agent.ingestion.providers import RSSIngestProvider
from news_agent.storage.models import Article, Source
from news_agent.storage.repositories import ArticleRepository
from news_agent.v2.capture import capture_article, capture_item, item_metadata
from news_agent.v2.discovery import hybrid_search
from news_agent.v2.models import EventEvidence, EventRevision, MarketObservation

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_vector_review_only_pairs_compatible_current_public_evidence(sessions):  # noqa: F811
    now = datetime.now(UTC) - timedelta(minutes=1)
    issuer = uuid4().hex
    async with sessions() as session:
        session.info["capture_members"] = [
            SimpleNamespace(name="Synthetic", ticker="SYN", issuer_id=issuer, aliases=[]),
        ]
        source = Source(name="Public", url=f"https://example.com/{issuer}", external_account="")
        session.add(source)
        await session.flush()
        ids = []
        for i, (model, age, period) in enumerate([
            ("first", 1, "Q1"), ("first", 0, "Q1"), ("other", 0, "Q1"),
            ("first", 0, "Q2"), ("first", 48, "Q1"),
        ]):
            row = await capture_item(
                session, source, url=f"{source.url}/{i}", title=f"Synthetic {issuer} {i}",
                text="Annual revenue outlook", observed_at=now,
                published_at=now - timedelta(hours=age), metadata={"fiscal_period": period},
            )
            row.embedding = [1.0] * 1536
            row.embedding_model = model
            row.metadata_json = {**row.metadata_json, "embedding_at": now.isoformat()}
            ids.append(row.id)
        await session.flush()
        script = (Path(__file__).parents[2] / "scripts/review-story-candidates.sql").read_text()
        query = script[script.index("WITH recent AS"):script.index("ROLLBACK;")]
        connection = await session.connection()
        pairs = [(r.newer_id, r.earlier_id) for r in await connection.exec_driver_sql(query)
                 if r.newer_id in ids]
        assert pairs == [(ids[1], ids[0])]
        source.enabled = False
        await session.flush()
        assert not any(r.newer_id in ids for r in await connection.exec_driver_sql(query))


async def test_atom_update_cannot_renew_an_alert_or_inherit_old_publication(
    flow,  # noqa: F811
    monkeypatch,
):
    payload = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
    <title>Revised Nvidia guidance</title><link href="{flow.url}/story"/>
    <updated>{flow.now.isoformat(timespec="seconds")}</updated></entry></feed>""".encode()
    monkeypatch.setattr("news_agent.ingestion.feeds.urlopen", lambda *a, **k: BytesIO(payload))
    async with flow.sessions() as session:
        source = await session.scalar(select(Source).where(Source.url == flow.url))
        (item,) = RSSIngestProvider().fetch_items(source, timeout_seconds=5)
        article, changed = await ArticleRepository(session).upsert_article(
            source_id=source.id,
            url=item.url,
            title=item.title,
            content_hash="correction",
            category=source.category,
            published_at=item.published_at,
            provider_metadata=item_metadata(item),
        )
        assert changed and article.revision == 2 and article.published_at is None
        observation = await capture_article(session, article, source)
        assert observation.published_at is None and not observation.eligible
        assert observation.updated_at == flow.now.replace(microsecond=0)
        items = await flow.service._articles(
            session, since=flow.now - timedelta(minutes=5), now=datetime.now(UTC)
        )
        assert all(e.url != item.url for e in items)


async def test_unverified_or_mismatched_article_cannot_be_backfilled(sessions):  # noqa: F811
    async with sessions() as session:
        sources = [
            Source(
                name="Test",
                url="https://example.org/" + uuid4().hex,
                external_account="",
                provider="rss",
                enabled=True,
            )
            for _ in range(2)
        ]
        session.add_all(sources)
        await session.flush()
        article = Article(
            source_id=sources[0].id,
            source_verified=False,
            url="https://example.org/" + uuid4().hex,
            title="Unverified pre-migration article",
            content_hash=uuid4().hex,
        )
        session.add(article)
        await session.flush()
        assert await capture_article(session, article, sources[0], historical=True) is None
        article.source_verified = True
        assert await capture_article(session, article, sources[1]) is None
        assert await session.scalar(
            select(MarketObservation).where(MarketObservation.article_id == article.id)
        ) is None


@pytest.mark.asyncio
async def test_recovered_publication_date_is_evidence_without_new_event(sessions):  # noqa: F811
    async with sessions.begin() as session:
        source = Source(name="recovered", url="https://example.org/" + uuid4().hex,
                        external_account="", provider="rss", enabled=True)
        session.add(source)
        await session.flush()
        args = dict(url="https://example.org/" + uuid4().hex, title="Older evidence",
                    text="Same source text", published_at=None, metadata={})
        first = await capture_item(session, source, **args, historical=True)
        recovered = await capture_item(session, source, **{
            **args, "published_at": datetime.now(UTC) - timedelta(days=2),
            "metadata": {"publication_time_recovered": True},
        })
        assert recovered.id != first.id and recovered.published_at is not None
        assert recovered.metadata_json["historical_partial"] is True
        assert not list(await session.scalars(select(EventEvidence).where(
            EventEvidence.observation_id == recovered.id,
        )))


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


@pytest.mark.asyncio
async def test_backfill_preserves_missing_dates_and_reuses_only_current_compatible_vectors(
    sessions,  # noqa: F811
):  # noqa: F811
    from sqlalchemy import func

    from news_agent.storage.models import ArticleEmbedding
    from news_agent.v2.capture import backfill_batch
    from news_agent.v2.models import SourceCursor

    now = datetime.now(UTC)
    key = uuid4().hex
    async with sessions.begin() as session:
        source = Source(
            name=key,
            url=f"https://example.com/{key}/feed",
            external_account="",
            fetch_mode="poll",
            provider="rss",
            enabled=True,
        )
        session.add(source)
        await session.flush()
        first_id = (await session.scalar(select(func.max(Article.id)))) or 0
        articles = []
        for i in range(3):
            article = Article(
                source_id=source.id,
                url=f"https://example.com/{key}/{i}",
                title=f"Synthetic historical {key} {i}",
                extracted_text="evidence",
                content_hash=f"{key}{i}",
                category="markets",
                revision=2,
                published_at=None if i == 0 else now,
            )
            session.add(article)
            articles.append(article)
        await session.flush()
        cursor = await session.get(SourceCursor, "backfill:articles")
        if cursor is None:
            cursor = SourceCursor(source_identity="backfill:articles")
            session.add(cursor)
        cursor.cursor = {"last_id": first_id, "high_water": articles[-1].id}
        for i, article in enumerate(articles):
            session.add(
                ArticleEmbedding(
                    article_id=article.id,
                    embedding=[1.0] * 1536,
                    embedding_model="same" if i < 2 else "different",
                    chunk_metadata={"article_revision": 2 if i != 1 else 1},
                )
            )
        await session.flush()
        before = await session.scalar(select(func.count()).select_from(EventRevision))
        result = await backfill_batch(session, embedding_model="same", limit=3)
        assert result["saved"] == 3 and result["reused_vectors"] == 1
        assert await session.scalar(select(func.count()).select_from(EventRevision)) == before
        observations = list(
            await session.scalars(
                select(MarketObservation)
                .where(MarketObservation.source_id == source.id)
                .order_by(MarketObservation.id)
            )
        )
        assert observations[0].published_at is None
        assert not observations[0].eligible
        assert observations[0].embedding_model == "same"
        assert all(row.embedding is None for row in observations[1:])
        assert all(row.metadata_json["historical_partial"] for row in observations)
        assert (await backfill_batch(session, embedding_model="same", limit=3))["saved"] == 0
        unchanged = await capture_article(session, articles[1], source)
        assert unchanged.id == observations[1].id
        assert await session.scalar(select(func.count()).select_from(EventRevision)) == before
        corrected = await capture_item(
            session,
            source,
            url=articles[1].url,
            title="A live correction " + key,
            text="new facts",
            published_at=now,
            metadata={},
            observed_at=now + timedelta(seconds=1),
        )
        event = await session.scalar(
            select(EventRevision)
            .join(EventEvidence)
            .where(EventEvidence.observation_id == corrected.id)
        )
        assert event and not event.payload["historical_partial"]
