"""Exercise the scheduler adapter with real V2 capture inside a rolled-back test transaction."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_alert_storage_postgres import URL, safe_url

from news_agent.discovery import models as db
from news_agent.discovery import runtime
from news_agent.discovery.coverage import Company, Policy, Roster
from news_agent.settings import Settings
from news_agent.v2.feed_catalog import ISSUER_FEEDS
from news_agent.v2.issuer_feeds import _capture_release, issuer_source
from news_agent.v2.models import MarketObservation

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
FEED, PATH, ISSUER = ISSUER_FEEDS["AMD"]
LINK = "https://ir.amd.com" + PATH + "1001/fixture"
START = datetime(2025, 1, 1, tzinfo=UTC)


def plan(version="reviewed", *, parent=None):
    company = Company(
        ticker="AMD",
        issuer=ISSUER,
        parent=parent,
        name="Fixture",
        role="supplier",
        industry="Optics",
        status="verified",
        exchange="NASDAQ",
        operating=True,
        domicile="US",
    )
    policy = Policy(
        source=FEED,
        issuer=ISSUER,
        publisher="Fixture",
        host="ir.amd.com",
        path=PATH,
        valid_from=START,
        expires=START + timedelta(days=3650),
        rights_ref="fixture-only",
        uses={"fetch", "store", "index", "quote"},
        quote_limit=220,
    )
    return runtime.Enrollment(
        roster=Roster(
            version=version,
            effective=START + timedelta(days=int(version != "reviewed")),
            companies=(company,),
            sources=(policy,),
        ),
        product="optical",
    )


async def test_enrollment_cli_rejects_unknown_parent_and_fixture_permissions(monkeypatch):
    settings = Settings(_env_file=None, discovery_mode="capture")
    monkeypatch.setattr(runtime, "get_settings", lambda: settings)
    monkeypatch.setattr(runtime, "create_session_factory", lambda _: pytest.fail("database"))
    with pytest.raises(ValueError, match="parent"):
        await runtime._register(plan())
    with pytest.raises(PermissionError, match="Test rights"):
        await runtime._register(plan(parent=ISSUER))


@pytest.fixture
async def fixture():
    engine = create_async_engine(safe_url())
    settings = Settings(
        _env_file=None,
        change_capture_enabled=True,
        issuer_feeds_enabled=True,
        discovery_mode="capture",
        discovery_capture_roster="reviewed",
    )
    try:
        async with engine.connect() as connection, connection.begin() as tx:
            factory = async_sessionmaker(connection, join_transaction_mode="create_savepoint")
            async with factory.begin() as session:
                source = await issuer_source(session, "AMD")
                await session.flush()
                at = await session.scalar(select(func.clock_timestamp()))
                await session.run_sync(runtime.enroll, plan(), at)
                assert source.id
            yield factory, settings
            await tx.rollback()
    finally:
        await engine.dispose()


async def release(factory, body, *, title="Fixture", link=LINK):
    async with factory.begin() as session:
        at = await session.scalar(select(func.clock_timestamp()))
        source = await issuer_source(session, "AMD")
        await _capture_release(
            session,
            source,
            "AMD",
            dict(
                title=title,
                text=body,
                url=link,
                published_at=at - timedelta(seconds=5),
            ),
            at,
        )


async def test_commit_retry_and_correction(fixture, monkeypatch):
    factory, settings = fixture
    await release(factory, "The optical order ID: ZX-123 totaled $20 million for Q1 2027.")
    capture = runtime.capture

    def crash(*args, **kwargs):
        capture(*args, **kwargs)
        raise RuntimeError("before commit")

    monkeypatch.setattr(runtime, "capture", crash)
    assert await runtime.capture_cycle(factory, settings) == {"failed": 1}
    async with factory() as session:
        assert not await session.scalar(select(db.events.c.id))
    monkeypatch.setattr(runtime, "capture", capture)
    assert await runtime.capture_cycle(factory, settings) == {
        "admitted": 1,
        "dedup_checked": 1,
        "dedup_distinct": 1,
    }
    assert await runtime.capture_cycle(factory, settings) == {}
    facts = text("SELECT count(*) FROM discovery_read_facts")
    async with factory.begin() as session:
        assert await session.scalar(facts) == 1
        source = await issuer_source(session, "AMD")
        source.enabled = False
        await session.flush()
        assert await session.scalar(facts) == 0
        source.enabled = True
    await release(factory, "The optical order # ZX-123 was withdrawn for Q1 2027.")
    async with factory() as session:
        # The read barrier must work even before the next worker tick.
        assert await session.scalar(facts) == 0
    assert await runtime.capture_cycle(factory, settings) == {
        "admitted": 1,
        "dedup_checked": 1,
        "dedup_update": 1,
    }
    async with factory() as session:
        assert list(
            await session.scalars(select(db.events.c.validity).order_by(db.events.c.revision))
        ) == ["active", "withdrawn"]
        assert not await session.scalar(select(func.bool_or(db.intervals.c.complete)))
        assert await session.scalar(select(func.count()).select_from(db.receipts)) == 2
    await release(factory, "This item was withdrawn.", title="Withdrawn: Fixture")
    assert await runtime.capture_cycle(factory, settings) == {"excluded": 1, "failed": 1}
    async with factory() as session:
        assert not await session.scalar(select(db.policies.c.enabled))


async def test_identity_clock_and_stale_roster(fixture):
    factory, settings = fixture
    body = "The optical order #ZX-123 totaled $20 million for Q1 2027."
    for i in range(5):
        link = LINK + str(i)
        await release(factory, body if i else body.replace("#ZX-123", ""), link=link)
        async with factory.begin() as session:
            row = await session.scalar(
                select(MarketObservation).where(MarketObservation.url == link)
            )
            if i == 1:
                row.public = False
            if i == 2:
                row.metadata_json = row.metadata_json | {"issuer_id": "wrong"}
            if i == 3:
                row.metadata_json = row.metadata_json | {"partial_history": True}
            if i == 4:
                row.observed_at = START
    assert await runtime.capture_cycle(factory, settings) == {"excluded": 2, "unresolved": 1}
    async with factory.begin() as session:
        assert not await session.scalar(select(db.articles.c.id))
        await session.run_sync(runtime.enroll, plan("next"), datetime.now(UTC))
    assert await runtime.capture_cycle(factory, settings) == {"failed": 1}
    with pytest.raises(ValidationError):
        Settings(_env_file=None, discovery_capture_roster="unapproved", discovery_mode="off")


async def test_pending_correction_hidden_across_batch_boundary(fixture):
    factory, settings = fixture
    await release(factory, "The optical order #ZX-123 totaled $20 million for Q1 2027.")
    assert await runtime.capture_cycle(factory, settings) == {
        "admitted": 1,
        "dedup_checked": 1,
        "dedup_distinct": 1,
    }
    for index in range(29):
        await release(factory, "No identified commitment.", link=f"{LINK}-other-{index}")
    await release(factory, "The optical order #ZX-123 was withdrawn for Q1 2027.")
    assert await runtime.capture_cycle(factory, settings) == {"unresolved": 28}
    async with factory() as session:
        assert not await session.scalar(text("SELECT count(*) FROM discovery_read_facts"))
    assert await runtime.capture_cycle(factory, settings) == {
        "unresolved": 1,
        "admitted": 1,
        "dedup_checked": 1,
        "dedup_update": 1,
    }
    assert await runtime.capture_cycle(factory, settings) == {}


async def test_capture_obeys_database_cutover_and_never_adopts_a_new_epoch(fixture):
    factory, settings = fixture
    await release(factory, "The optical order #ZX-123 totaled $20 million for Q1 2027.")
    async with factory.begin() as session:
        epoch = await session.scalar(text("SELECT public.switch_theme_writer(0, 'discovery')"))
    assert await runtime.capture_cycle(factory, settings) == {"failed": 1}
    settings.discovery_mode = "shadow"
    settings.discovery_writer_epoch = epoch
    assert await runtime.capture_cycle(factory, settings) == {
        "admitted": 1,
        "dedup_checked": 1,
        "dedup_distinct": 1,
    }
    async with factory.begin() as session:
        await session.scalar(text("SELECT public.switch_theme_writer(1, 'paused')"))
        await session.scalar(text("SELECT public.switch_theme_writer(2, 'discovery')"))
    await release(factory, "The optical order #ZX-123 was withdrawn for Q1 2027.")
    assert await runtime.capture_cycle(factory, settings) == {"failed": 1}
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(db.receipts)) == 1
        assert not await session.scalar(text("SELECT count(*) FROM discovery_read_facts"))
    settings.discovery_writer_epoch = 3
    assert await runtime.capture_cycle(factory, settings) == {
        "admitted": 1,
        "dedup_checked": 1,
        "dedup_update": 1,
    }


async def test_shadow_match_reports_fallback_without_merging_distinct_orders(fixture):
    factory, settings = fixture
    await release(factory, "The optical order #ZX-123 totaled $20 million for Q1 2027.")
    first = await runtime.capture_cycle(factory, settings)
    assert first == {"admitted": 1, "dedup_checked": 1, "dedup_distinct": 1}
    await release(
        factory,
        "The optical order #ZX-456 totaled $20 million for Q1 2027.",
        link=LINK + "-different-order",
    )
    assert await runtime.capture_cycle(factory, settings) == {
        "admitted": 1,
        "dedup_checked": 1,
        "dedup_distinct": 1,
        "dedup_fallback": 1,
    }
    assert await runtime.capture_cycle(factory, settings) == {}
    async with factory() as session:
        assert set(await session.scalars(select(db.events.c.commitment))) == {"ZX-123", "ZX-456"}
        assert await session.scalar(select(func.count()).select_from(db.receipts)) == 2
        assert set(await session.scalars(select(db.receipts.c.status))) == {"admitted"}
        assert not await session.scalar(select(func.count(db.passages.c.embedding)))
