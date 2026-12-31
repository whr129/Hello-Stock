"""Registry and collection share one prospective company identity."""

import hashlib
import json
from datetime import timedelta
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.util import load_python_file
from sqlalchemy import select, text
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.storage.models import Source
from news_agent.v2.capture import capture_item
from news_agent.v2.feed_catalog import ISSUER_FEEDS
from news_agent.v2.headlines import configure_scope
from news_agent.v2.issuer_feeds import collect_issuer_feeds
from news_agent.v2.models import EventIssuer, MarketObservation, RegistryVersion, SourceCursor
from news_agent.v2.registry import load_registry

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_upgrade_preserves_custom_fingerprint_and_rejects_ambiguous_lists(sessions):  # noqa: F811
    migration = load_python_file("migrations/versions", "0023_company_registry.py")

    def upgrade(connection):
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

    async with sessions() as session:
        connection = await session.connection()
        # Rehearse the 0022 schema in this transaction only.
        await session.execute(text("CREATE SCHEMA registry_rehearsal"))
        await session.execute(text("SET LOCAL search_path TO registry_rehearsal"))
        await connection.run_sync(SourceCursor.__table__.create)
        member = dict(
            issuer_id="one", name=" Custom Corp ", ticker="ONE", aliases=[], news_names=[]
        )
        members = [member, dict(member, issuer_id="two", name="one", ticker="TWO")]
        cursor = SourceCursor(source_identity="gdelt:discovery", cursor={"members": members})
        session.add(cursor)
        await session.flush()
        with pytest.raises(ValueError, match="company list"):
            await connection.run_sync(upgrade)
        digest = hashlib.sha256(json.dumps([member], sort_keys=True).encode()).hexdigest()
        cursor.cursor = {"members": [member], "scope_id": digest, "latest_feed_time": "prior"}
        await session.flush()
        await connection.run_sync(upgrade)
        await session.refresh(cursor)
        registry = await load_registry(session)
        assert registry.manifest()["scope_id"] == digest
        assert registry.find("Custom Corp").ticker == "ONE"
        assert cursor.cursor == {"scope_id": digest, "latest_feed_time": "prior"}


async def test_registry_links_new_events_without_a_ranking_roster(sessions, monkeypatch):  # noqa: F811
    amd = ISSUER_FEEDS["AMD"][2]
    member = {
        "issuer_id": amd,
        "name": "Advanced Micro Devices, Inc.",
        "ticker": "AMD",
        "news_names": ["Advanced Micro Devices"],
    }
    async with sessions() as session:
        await configure_scope(session, {"members": [dict(member, issuer_id="displaced")]})
        await configure_scope(session, {"members": [member]})
        registered = await session.scalar(
            select(RegistryVersion.registered_at).order_by(RegistryVersion.id.desc()).limit(1)
        )
        now = registered + timedelta(seconds=2)
        source = Source(name="Press", url="https://example.org/" + uuid4().hex, external_account="")
        session.add(source)
        await session.flush()
        row = await capture_item(
            session,
            source,
            url=source.url,
            title="Advanced Micro Devices reports earnings",
            text="Results",
            observed_at=now,
            published_at=now,
            metadata={},
        )
        link = await session.scalar(select(EventIssuer).where(EventIssuer.observation_id == row.id))
        assert link.issuer_id == amd and link.relationship == "mention"
        root = "https://ir.amd.com/news-events/press-releases/detail/111/"
        items = [
            {
                "url": root + uuid4().hex,
                "title": "Earnings release",
                "text": "Financial results for the fiscal period.",
                "published_at": stamp,
            }
            for stamp in (now, registered - timedelta(microseconds=1))
        ]
        monkeypatch.setattr(
            "news_agent.v2.issuer_feeds.fetch_releases",
            lambda *a, **k: {"items": items, "sampled_pages": 0, "page_errors": 0},
        )
        await collect_issuer_feeds(session, tickers=["AMD"], now=now)
        links = await session.execute(
            select(MarketObservation.url, EventIssuer.issuer_id)
            .join(EventIssuer, EventIssuer.observation_id == MarketObservation.id)
            .where(MarketObservation.url.in_([item["url"] for item in items]))
        )
        assert links.all() == [(items[0]["url"], amd)]


async def test_registered_aliases_are_dated_and_tags_preserve_leads(sessions):  # noqa: F811
    company = {"issuer_id": "company", "name": "Sample Corp", "ticker": "SAM"}
    async with sessions() as session:
        initial = await configure_scope(session, {"members": [company]})
        first = await session.scalar(select(RegistryVersion).order_by(RegistryVersion.id.desc()))
        tagged = {**company, "industry": "Memory", "keywords": ["DRAM"]}
        assert await configure_scope(session, {"members": [tagged]}) == initial
        current = await session.scalar(select(RegistryVersion).order_by(RegistryVersion.id.desc()))
        await configure_scope(session, {"members": [tagged]})
        assert (
            await session.scalar(select(RegistryVersion.id).order_by(RegistryVersion.id.desc()))
            == current.id
        )
        assert current.id != first.id
        update = await configure_scope(session, {"members": [dict(tagged, aliases=["SAMX"])]})
        assert update["scope_id"] != initial["scope_id"]
        assert (await load_registry(session, first.registered_at)).find("SAMX") is None
        assert (await load_registry(session)).find("SAMX").ticker == "SAM"
