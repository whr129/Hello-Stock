"""Independent fictional inventories reconcile only the isolated, rolled-back database."""

import json
from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text
from test_alert_storage_postgres import URL
from test_discovery_capture_runtime_postgres import FEED
from test_discovery_capture_runtime_postgres import fixture as capture_fixture  # noqa: F401
from test_discovery_reader_postgres import reader, restricted
from test_discovery_walkthrough_postgres import conn, day, document  # noqa: F401

from news_agent.discovery import models as db
from news_agent.discovery.inventory import Edition, Inventory, reconcile
from news_agent.discovery.publication import revoke
from news_agent.discovery.writer import capture, fingerprint
from news_agent.storage.models import Source

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


def manifest(source="A", documents=(), **updates):
    return Inventory(
        **{
            "roster": "optics-v1",
            "source": source,
            "archive_url": f"https://{source.lower()}.invalid/independent-archive/",
            "review_ref": "fixture-only/independent-inventory-1",
            "independent_complete": True,
            "start": day(5),
            "end": day(11),
            "reviewed_at": day(12),
            "editions": tuple(
                Edition(
                    provider_key=doc.provider_key,
                    revision=revision,
                    fingerprint=fingerprint(doc.body, doc.commitment, doc.product, doc.origin),
                )
                for revision, doc in documents
            ),
            **updates,
        }
    )


def test_complete_inventory_repairs_gap_at_current_knowledge_time(conn):  # noqa: F811
    doc = document(0)
    gen, status = capture(conn, "A", [doc], start=day(5), now=day(10), complete=False)
    assert status == ["admitted"]
    get = reader(conn)
    before = get("get_events", start=day(5), end=day(11), as_of=day(11))
    inventories = [manifest("A", [(1, doc)]), manifest("B"), manifest("C")]
    for inventory in inventories:
        result = reconcile(conn, inventory, day(12))
        assert result["status"] == "matched"
        assert reconcile(conn, inventory, day(12)) == result
    assert conn.scalar(select(db.checkpoints.c.generation)) == gen
    reason = json.loads(
        conn.scalar(select(db.intervals.c.reason).order_by(db.intervals.c.generation.desc()))
    )
    assert reason["inventory"]["review_ref"] == inventories[-1].review_ref
    restricted(conn)
    get = reader(conn)
    scope = dict(start=day(5), end=day(11))
    assert get("get_events", **scope, as_of=day(11))["status"] == "partial"
    current = get("get_events", **scope, as_of=day(12))
    assert current["status"] == "ok" and current["coverage"]["covered_period"] == 3
    assert len(current["items"]) == 1
    assert before["coverage"]["covered_period"] == 0


def test_later_inventory_mismatch_invalidates_current_coverage_but_preserves_pin(conn):  # noqa: F811
    for source in "ABC":
        assert reconcile(conn, manifest(source), day(12))["status"] == "matched"
    get = reader(conn)
    scope = dict(start=day(5), end=day(11))
    before = get("get_events", **scope, as_of=day(12))
    assert before["status"] == "ok"
    revision = manifest("A", [(1, document(0))], reviewed_at=day(13))
    assert reconcile(conn, revision, day(13))["status"] == "gap"
    assert get("get_events", **scope, as_of=day(14))["status"] == "partial"
    assert get("get_events", **scope, read_pin=before["read_pin"])["status"] == "ok"


def test_inventory_rejects_stale_roster_rights_dates_and_paused_writer(conn):  # noqa: F811
    for updates in (
        {"roster": "old"},
        {"start": day(1) - timedelta(seconds=1)},
        {"reviewed_at": day(14)},
        {"archive_url": "https://elsewhere.invalid/archive/"},
    ):
        with pytest.raises((ValueError, PermissionError)):
            reconcile(conn, manifest(**updates), day(12))
    assert conn.scalar(select(func.count()).select_from(db.intervals)) == 0
    revoke(conn, "A", day(12))
    with pytest.raises(PermissionError):
        reconcile(conn, manifest(), day(12))
    conn.execute(text("SELECT public.switch_theme_writer(1, 'paused')"))
    with pytest.raises(PermissionError):
        reconcile(conn, manifest("B"), day(12))


def test_manifest_cannot_be_the_same_feed_or_hide_duplicate_editions():
    with pytest.raises(ValidationError):
        manifest(source="https://a.invalid/feed", archive_url="https://a.invalid/feed")
    with pytest.raises(ValidationError):
        manifest(documents=[(1, document(0)), (1, document(0))])
    with pytest.raises(ValidationError):
        manifest(independent_complete=False)


async def test_disabling_bound_source_revokes_previously_certified_coverage(
    capture_fixture,  # noqa: F811
):
    factory, _ = capture_fixture
    async with factory.begin() as session:
        now = await session.scalar(select(func.clock_timestamp()))
        registered = await session.scalar(select(db.generations.c.known_at).join(db.rosters))
        inventory = manifest(
            source=FEED,
            roster="reviewed",
            archive_url="https://ir.amd.com/independent-archive/",
            start=registered,
            end=now,
            reviewed_at=now,
        )
        result = await session.run_sync(lambda sync: reconcile(sync.connection(), inventory, now))
        assert result["status"] == "matched"
        assert await session.scalar(text("SELECT bool_and(permitted) FROM discovery_read_coverage"))
        await session.execute(
            Source.__table__.update().where(Source.url == FEED).values(enabled=False)
        )
        assert not await session.scalar(
            text("SELECT bool_or(permitted) FROM discovery_read_coverage")
        )
        with pytest.raises(PermissionError):
            await session.run_sync(lambda sync: reconcile(sync.connection(), inventory, now))
