"""An older RSS response must not undo a correction already captured."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_alert_storage_postgres import URL, safe_url

from news_agent.ingestion.dedupe import content_hash
from news_agent.storage.models import Source
from news_agent.storage.repositories import ArticleRepository
from news_agent.v2.capture import capture_article, capture_item

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest_asyncio.fixture
async def rss_session():
    engine = create_async_engine(safe_url())
    async with engine.connect() as connection:
        transaction = await connection.begin()
        async with async_sessionmaker(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )() as session:
            yield session
        await transaction.rollback()
    await engine.dispose()


async def test_census_migration_preserves_ids_and_refuses_lossy_downgrade(rss_session):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.util import load_python_file
    from sqlalchemy.exc import IntegrityError

    migration = load_python_file("migrations/versions", "0024_census_indicators.py")

    def check(connection):
        sql = connection.exec_driver_sql
        sql("CREATE TEMP TABLE sources AS SELECT * FROM public.sources WITH NO DATA")
        sql("CREATE TEMP TABLE articles AS SELECT * FROM public.articles WITH NO DATA")
        sql("ALTER TABLE articles DROP COLUMN feed_item_id, "
            "ADD CONSTRAINT uq_articles_url_source UNIQUE NULLS NOT DISTINCT (url, source_id)")
        sql("""INSERT INTO sources (id, provider, url) VALUES
            (1,'rss','https://www.census.gov/economic-indicators/indicator.xml'),
            (2,'rss','https://example.org/feed')""")
        sql("""INSERT INTO articles (id, source_id, url, source_verified, provider_metadata) VALUES
            (10,1,'https://www.census.gov/a',true,'{"provider_key":"adv_mrts"}'),
            (20,1,'https://www.census.gov/b',true,'{}'),
            (30,2,'https://www.census.gov/a',true,'{"provider_key":"adv_mrts"}')""")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            rows = sql("SELECT id, feed_item_id, source_verified FROM articles ORDER BY id")
            assert rows.all() == [(10, "adv_mrts", True), (20, None, False), (30, None, True)]
            sql("""INSERT INTO articles (id, source_id, url, feed_item_id)
                VALUES (40,1,'https://www.census.gov/a','adv_mwts')""")
            with pytest.raises(IntegrityError), connection.begin_nested():
                migration.downgrade()
            assert sql("SELECT count(feed_item_id) FROM articles").scalar_one() == 2

    await (await rss_session.connection()).run_sync(check)


async def test_census_replay_and_correction_keep_distinct_citations(rss_session):
    from news_agent.alerts.evidence import (
        ArticleEvidence,
        event_identity,
        latest_evidence,
        same_event,
    )
    from news_agent.alerts.service import MarketAlertService, build_evidence_state
    from news_agent.settings import Settings
    from news_agent.storage.models import Article

    feed = "https://www.census.gov/economic-indicators/indicator.xml"
    link = "https://www.census.gov/econ/indicators/index.html"
    source = Source(name="Census", provider="rss", url=feed, external_account=feed)
    rss_session.add(source)
    await rss_session.flush()
    service = MarketAlertService(None, Settings(_env_file=None, openai_api_key=""))
    repo = ArticleRepository(rss_session)
    published = datetime.now(UTC) - timedelta(hours=2)

    async def record(key, value, when=published):
        title = "Advance economic indicators"
        row, changed = await repo.upsert_article(
            source_id=source.id, url=link, title=title, extracted_text=value,
            category="macro", published_at=when, content_hash=content_hash(title, value, link),
            provider_metadata={"provider_key": key},
        )
        observation = await capture_article(rss_session, row, source)
        assert observation.provider_key == key
        assert (observation.article_id, observation.article_revision) == (row.id, row.revision)
        return service._evidence(row, source), changed

    a, _ = await record("adv_mrts", "Retail sales rose 2%")
    # Before 0024 both observations referenced the same article, even with distinct GUIDs.
    old = await capture_item(
        rss_session, source, url=link, title=a.title, text="Wholesale sales rose 3%",
        published_at=published, metadata={"provider_key": "adv_mwts"},
        article=await rss_session.get(Article, int(a.article_id)),
    )
    b, _ = await record("adv_mwts", "Wholesale sales rose 3%")
    assert old.article_id == int(a.article_id)
    assert a.article_id != b.article_id
    assert a.url == b.url == link and a.source_id == b.source_id
    state = build_evidence_state([a, b])
    assert len(latest_evidence([ArticleEvidence.model_validate(r) for r in state["evidence"]])) == 2
    assert not same_event(event_identity(a), event_identity(b))
    assert await record("adv_mrts", a.text) == (a, False)
    revised, changed = await record(
        "adv_mrts", "Retail sales rose 4%", published + timedelta(hours=1)
    )
    assert changed and revised.article_id == a.article_id and revised.revision == 2
    assert await record("adv_mrts", a.text) == (revised, False)
    assert await record("adv_mwts", b.text) == (b, False)


@pytest.mark.parametrize("article_store", [False, True])
async def test_old_rss_replay_cannot_undo_a_correction(rss_session, article_store):
    session = rss_session
    now = datetime.now(UTC)
    published = now - timedelta(hours=1)
    source = Source(
        name="Synthetic RSS",
        provider="rss",
        url=f"https://example.com/{uuid4().hex}",
        external_account="",
        enabled=True,
    )
    session.add(source)
    await session.flush()

    async def write(body, stamp=published, metadata=None):
        metadata = metadata or {}
        title = "Synthetic company earnings outlook"
        url = source.url + "/story"
        if article_store:
            article, _ = await ArticleRepository(session).upsert_article(
                source_id=source.id,
                url=url,
                title=title,
                content_hash=content_hash(title, body, url),
                category="market_news",
                published_at=stamp,
                extracted_text=body,
                provider_metadata=metadata,
            )
            return await capture_article(session, article, source, observed_at=now)
        return await capture_item(
            session,
            source,
            url=url,
            title=title,
            text=body,
            published_at=stamp,
            metadata=metadata,
            observed_at=now,
            eligible=False,
        )

    original = await write("Quarterly earnings guidance is $4.00 a share.")
    corrected = await write("Corrected quarterly earnings guidance is $4.50 a share.")
    assert corrected.revision == original.revision + 1
    assert (await write(original.excerpt)).id == corrected.id
    assert (await write("Older publication", published - timedelta(seconds=5))).id == corrected.id
    restored = await write(
        original.excerpt, metadata={"updated_parsed": (now - timedelta(seconds=1)).isoformat()}
    )
    assert restored.revision == corrected.revision + 1
    assert restored.excerpt == original.excerpt
    assert (await write(corrected.excerpt)).id == restored.id


async def test_withdrawal_and_timestamp_repair_are_preserved(rss_session):
    session = rss_session
    now = datetime.now(UTC)
    source = Source(
        name="Synthetic RSS",
        provider="rss",
        url=f"https://example.com/{uuid4().hex}",
        external_account="",
        enabled=True,
    )
    session.add(source)
    await session.flush()
    args = dict(
        url=source.url + "/story",
        title="Synthetic guidance",
        text="Guidance was raised.",
        published_at=None,
        metadata={},
        observed_at=now,
        eligible=False,
    )
    first = await capture_item(session, source, **args)
    args["published_at"] = now - timedelta(hours=1)
    repaired = await capture_item(session, source, **args)
    assert repaired.revision == first.revision + 1
    withdrawn = await capture_item(session, source, **(args | {"metadata": {"withdrawn": True}}))
    assert withdrawn.revision == repaired.revision + 1
    assert (await capture_item(session, source, **args)).id == withdrawn.id


async def test_feed_ordering_ignores_future_clocks(rss_session):
    session = rss_session
    now = datetime.now(UTC)
    sources = [
        Source(
            name="Synthetic",
            provider=provider,
            url=f"https://example.com/{uuid4().hex}",
            external_account="",
            enabled=True,
        )
        for provider in ("rss", "issuer_rss", "gdelt_gal")
    ]
    session.add_all(sources)
    await session.flush()
    for source in sources:
        args = dict(
            url=source.url + "/story",
            title="Synthetic guidance",
            text="Initial text.",
            published_at=now - timedelta(hours=1),
            metadata={"updated_parsed": (now + timedelta(days=1)).isoformat()},
            observed_at=now,
            eligible=False,
        )
        first = await capture_item(session, source, **args)
        corrected = await capture_item(
            session, source, **(args | {"text": "Corrected text.", "metadata": {}})
        )
        assert corrected.revision == first.revision + 1
        replay = await capture_item(session, source, **args)
        assert replay.id == corrected.id


@pytest.mark.parametrize("lane", ["fast", "bulk"])
async def test_mixed_feed_keeps_clean_stories_without_advancing_coverage(
    rss_session, monkeypatch, lane
):
    from unittest.mock import AsyncMock

    from sqlalchemy import select

    from news_agent.alerts.collector import FastNewsCollector
    from news_agent.graph.nodes import SchedulerNodes
    from news_agent.ingestion.feeds import FeedArticle
    from news_agent.settings import Settings
    from news_agent.v2.models import MarketObservation, SourceCursor
    from news_agent.v2.registry import Company, Registry, save_registry

    factory = async_sessionmaker(
        rss_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    settings = Settings(
        _env_file=None,
        telegram_bot_token="",
        openai_api_key="",
        change_capture_enabled=True,
        theme_discovery_mode="observe",
        v2_reports_enabled=True,
        llm_market_impact_classification_enabled=False,
    )
    now = datetime.now(UTC)
    feed = f"https://example.org/{uuid4().hex}"
    source = Source(
        name="Fixture",
        provider="rss",
        category="market_news",
        url=feed,
        external_account=feed,
        enabled=True,
        config={"discovery_enabled": True, "alert_enabled": True},
    )
    async with factory.begin() as session:
        session.add(source)
        await save_registry(
            session,
            Registry(members=[Company(issuer_id="test-stock", ticker="OCOR", name="Orion")]),
        )

    def article(key, title, amount="5"):
        return FeedArticle(
            title,
            feed + "/" + key,
            now - timedelta(minutes=2),
            f"<p>Earnings guidance rises to ${amount} billion.</p>",
            None,
            {},
        )

    title = "Orion raises Q3 revenue guidance"
    entries = [
        article("ambig", title),
        article("ambig", title, "3"),
        article("a?utm_source=news", title),
        article("b", title),
        article("c", "OCOR lifts third-quarter sales forecast"),
        article("d", "Orion raises Q4 revenue guidance"),
    ]
    monkeypatch.setattr("news_agent.ingestion.providers.parse_feed", lambda *a, **k: entries)
    monkeypatch.setattr("news_agent.ingestion.pacing.reserve_host", AsyncMock())
    if lane == "bulk":
        graph = SchedulerNodes(factory, settings)
        graph.trace_service = AsyncMock()
        payload = {
            key: getattr(source, key)
            for key in (
                "id",
                "name",
                "provider",
                "category",
                "url",
                "external_account",
                "config",
            )
        }
        result = await graph.fetch_parallel(
            {
                "job_type": "breaking_resources",
                "metadata": {"scheduled": True},
                "runtime_run_id": 1,
                "due_sources": [payload],
            }
        )
        result = await graph.normalize_dedupe(result)
        assert result["metadata"]["fetch_metrics"]["sources"]["cleaning_conflicts"] == 1
        assert result["metadata"]["story_copies"] == {"exact": 1, "hybrid": 1}
    else:
        result = await FastNewsCollector(factory, settings)._collect_source(source.id, now)
        assert result["failed"] == 1
    stored = await rss_session.get(Source, source.id)
    assert stored.poll_health["error"] == "conflicting_entries"
    assert stored.last_success_at is None and "alert_last_success_at" not in stored.config
    assert await rss_session.get(SourceCursor, f"capture:source:{source.id}") is None
    rows = list(
        await rss_session.scalars(
            select(MarketObservation)
            .where(MarketObservation.source_id == source.id)
            .order_by(MarketObservation.id)
        )
    )
    assert len(rows) == 4
    one, exact, hybrid, other = rows
    assert one.url == feed + "/a" and one.metadata_json["original_url"].endswith("utm_source=news")
    assert one.excerpt == "Earnings guidance rises to $5 billion."
    assert exact.metadata_json["story_match"] == "exact"
    assert hybrid.metadata_json["story_match"] == "hybrid"
    assert exact.metadata_json["story_root_id"] == hybrid.metadata_json["story_root_id"] == one.id
    assert "story_root_id" not in other.metadata_json


async def test_changed_tracking_tag_does_not_requeue_an_article(rss_session):
    url = f"https://example.com/{uuid4().hex}"
    source = Source(name="Feed", provider="rss", url=url, external_account=url, enabled=True)
    rss_session.add(source)
    await rss_session.flush()
    repo = ArticleRepository(rss_session)
    for label, expected in (("first", True), ("again", False)):
        article, changed = await repo.upsert_article(
            source_id=source.id, url=url, title="Earnings", content_hash="same",
            extracted_text="Quarterly revenue rose 10%.", category="market_news",
            provider_metadata={"original_url": f"{url}?utm_source={label}"},
        )
        assert changed is expected
        assert article.provider_metadata["original_url"] == url + "?utm_source=first"
