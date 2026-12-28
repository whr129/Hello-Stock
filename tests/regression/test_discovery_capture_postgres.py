"""Capture shadow and isolated immutable V2 import. The shared fixture always rolls back."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from test_alert_storage_postgres import URL
from test_discovery_walkthrough_postgres import conn, day, document  # noqa: F401

from news_agent.discovery import models as db
from news_agent.discovery.writer import (
    BackfillManifest,
    RecordedVector,
    capture,
    fingerprint,
    freeze_legacy,
    reconcile_archive,
    transfer_legacy,
)
from news_agent.storage.models import Source
from news_agent.v2.models import MarketObservation

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL fixture required")


@pytest.mark.parametrize("permitted", [False, True])
def test_scoped_capture_retains_shadow_evidence_and_distinct_orders(
    conn,  # noqa: F811
    permitted: bool,
) -> None:
    if permitted:
        conn.execute(
            db.policies.update()
            .where(db.policies.c.source == "B")
            .values(uses=["fetch", "quote", "store", "index", "model", "embed"])
        )
    original = document(1)
    vector = RecordedVector("fixture", day(8), (1.0,) + (0.0,) * 1535)
    # Matched vector and same issuer, product and period. A different order ID vetoes a merge.
    other = original.model_copy(
        update={
            "provider_key": "B2",
            "commitment": "B2",
            "body": "B was awarded new optical volume equipment in Q2 2026.",
        }
    )
    vectors = {fingerprint(doc.body): vector for doc in (original, other)}
    diagnostics = []
    gen, statuses = capture(
        conn,
        "B",
        [original, other],
        now=day(10),
        start=day(8),
        embeddings=vectors,
        shadow=diagnostics,
    )
    assert statuses == ["admitted", "admitted"]
    assert len(diagnostics) == 2
    first = conn.scalar(select(db.events.c.id).where(db.events.c.commitment == "B1"))
    result = diagnostics[1].match
    assert result.kind == "distinct" and result.key is None
    assert result.fallback is not permitted
    assert (first in result.candidates) is permitted
    assert conn.scalar(select(func.count(db.passages.c.embedding))) == (2 if permitted else 0)
    correction = []
    capture(conn, "B", [document(3)], now=day(12), start=day(10), expected=gen, shadow=correction)
    assert correction[0].match.kind == "update" and correction[0].match.key == first
    assert conn.scalar(select(func.count()).select_from(db.events)) == 3


def test_archive_audit_does_not_close_an_outage(conn) -> None:  # noqa: F811
    item = document(1)
    gen, _ = capture(conn, "B", [item], now=day(9), start=day(8))
    expected = {"B1": fingerprint(item.body, item.commitment, item.product, item.origin)}
    assert reconcile_archive(conn, "B", expected, start=day(8), now=day(9))["status"] == "matched"
    assert reconcile_archive(conn, "B", None, start=day(8), now=day(9))["status"] == "unverified"
    report = reconcile_archive(
        conn, "B", {"B1": "amended", "other": "missed"}, start=day(8), now=day(9)
    )
    assert report["changed"] == ["B1"] and report["missing"] == ["other"]
    gen, _ = capture(conn, "B", [], now=day(10), start=day(9), complete=False, expected=gen)
    gen, _ = capture(conn, "B", [], now=day(11), start=day(10), expected=gen)
    broken = reconcile_archive(conn, "B", expected, start=day(8), now=day(11))
    assert broken["status"] == "gap" and broken["checked_through"] == day(9)
    capture(conn, "B", [], now=day(12), start=day(9), expected=gen)
    assert reconcile_archive(conn, "B", expected, start=day(8), now=day(12))["status"] == "matched"


def test_restart_legacy_manifest_and_reconcile_tail(conn) -> None:  # noqa: F811
    original = document(1)
    capture(conn, "B", [original], start=day(8), now=day(9))
    sources = Source.__table__
    source = conn.scalar(
        sources.insert()
        .returning(sources.c.id)
        .values(url=f"https://b.invalid/releases/{uuid4().hex}", name="B", external_account="B")
    )
    items = MarketObservation.__table__

    def seed(provider_key: str, **changes) -> int:
        payload = dict(
            public=True,
            revision=1,
            provider_key=provider_key,
            url=original.url,
            published_at=day(6),
            observed_at=day(7),
            fingerprint=fingerprint(provider_key),
            source_identity=f"source:{source}",
            source_id=source,
            origin="b.invalid",
            excerpt=original.body,
            metadata_json={"issuer_id": "B"},
            title="Order",
        )
        return conn.scalar(items.insert().returning(items.c.id).values({**payload, **changes}))

    valid = seed("B1")
    revoked = seed("B2")
    seed("B3", excerpt="x" * 8000)
    seed("B4", metadata_json={"issuer_id": "A"})
    seed("B5", public=False)
    seed("B6", published_at=None)

    def freeze() -> BackfillManifest:
        return freeze_legacy(conn, source="B", source_id=source, product="optical", now=day(10))

    manifest = freeze()
    assert len(manifest.rows) == 5
    seed("B7")  # Discovered after the frozen manifest.
    conn.execute(items.update().where(items.c.id == revoked).values(public=False))
    with conn.begin_nested() as savepoint:
        probe = transfer_legacy(conn, manifest, now=day(10), size=1)
        assert probe["position"] == 1 and probe["admitted"] == 1
        savepoint.rollback()
    assert conn.scalar(select(func.count()).select_from(db.articles)) == 1
    assert transfer_legacy(conn, manifest, now=day(11), size=1) == probe
    from_disk = BackfillManifest.model_validate_json(manifest.model_dump_json())
    report = transfer_legacy(conn, from_disk, now=day(11))
    assert report["finished"] and report["total"] == 5
    assert report["reasons"] == dict(inaccessible=1, wrong_issuer=1, excerpt=1, time=1)
    assert sum(report[key] for key in ("admitted", "duplicate", "excluded", "unresolved")) == 5
    assert transfer_legacy(conn, manifest, now=day(12)) == report
    assert transfer_legacy(conn, manifest, now=day(12)) == report
    tail = transfer_legacy(conn, freeze(), now=day(12))
    assert tail["duplicate"] == tail["admitted"] == 1
    assert conn.scalar(
        select(db.articles.c.observed_at).where(db.articles.c.legacy_id == valid)
    ) == day(11)
    assert conn.scalar(select(func.count()).select_from(db.articles)) == 3
    assert conn.scalar(text("SELECT count(*) FROM discovery_read_facts")) == 1
    assert not conn.scalar(select(func.count()).select_from(db.decisions))
    assert not conn.scalar(select(func.count()).select_from(db.notices))
    altered = seed("B8")
    sealed = freeze()
    conn.execute(items.update().where(items.c.id == altered).values(excerpt="Altered text"))
    assert transfer_legacy(conn, sealed, now=day(13))["reasons"]["revision"] == 1
    conn.execute(db.policies.update().where(db.policies.c.source == "B").values(enabled=False))
    with pytest.raises(PermissionError):
        transfer_legacy(conn, manifest, now=day(13))
