"""Virtual clock + real pgvector, no production input or provider. Roll back every scenario."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from test_alert_storage_postgres import URL, safe_url

from news_agent.discovery import models as db
from news_agent.discovery.approval import Proposal, Vote
from news_agent.discovery.coverage import Policy, Roster
from news_agent.discovery.publication import owner_action, prepare, replay_vote
from news_agent.discovery.writer import Document, capture, register

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
PACK = json.loads(
    (Path(__file__).parents[1] / "evaluation/discovery/optical/optical.json").read_text()
)
MECHANISM = PACK["mechanism"]
VOTE = Vote(**PACK["vote"])


def day(n: int) -> datetime:
    return datetime(2026, 5, n, 16, tzinfo=UTC)


@pytest.fixture
def conn():
    engine = create_engine(make_url(safe_url()).set(drivername="postgresql+psycopg"))
    with engine.connect() as connection:
        with connection.begin() as tx:
            # Enroll only this safe_url-guarded, rollback-only fixture transaction.
            epoch = connection.scalar(text("SELECT public.switch_theme_writer(0, 'discovery')"))
            connection.execute(
                text("SELECT public.acquire_discovery_theme_lease(:epoch, 'private', 'off')"),
                {"epoch": epoch},
            )
            sources = [
                Policy(
                    source=i,
                    issuer=i,
                    publisher="Fictional " + i,
                    host=f"{i.lower()}.invalid",
                    path="/releases/",
                    rights_ref="fixture-only",
                    valid_from=PACK["effective"],
                    expires=datetime(2099, 1, 1, tzinfo=UTC),
                    uses={"fetch", "store", "index", "model", "quote", "export"},
                    quote_limit=250,
                )
                for i in "ABC"
            ]
            roster = Roster(
                **{k: PACK[k] for k in ("companies", "version", "effective")}, sources=sources
            )
            assert roster.audit(day(5), set("ABC"), optical=True)["three_possible"]
            register(connection, roster, day(1))
            yield connection
            tx.rollback()
    engine.dispose()


def document(index: int) -> Document:
    date, source, order, body = PACK["disclosures"][index]
    observed = day(int(date[-2:])) - timedelta(hours=2)
    return Document(
        provider_key=order,
        commitment=order,
        origin=source,
        product="optical",
        body=body,
        url=f"https://{source.lower()}.invalid/releases/{order}",
        published_at=observed,
        observed_at=observed,
    )


def poll(conn, index: int, *, expected: int = 0, **changes):
    doc = document(index).model_copy(update=changes)
    at = doc.observed_at + timedelta(hours=1)
    return capture(conn, doc.origin, [doc], start=at - timedelta(days=1), now=at, expected=expected)


def approve(conn):
    for idx in range(3):
        assert poll(conn, idx)[1] == ["admitted"]
    packet = prepare(conn, "optical", MECHANISM, day(10))
    assert packet.eligibility.eligible
    assert replay_vote(conn, packet, VOTE, day(10), preview_notice=True) == "approved"
    return packet


def test_clock_and_corrections(conn):
    poll(conn, 0)
    assert not prepare(conn, "optical", MECHANISM, day(6)).eligibility.eligible
    checkpoint, _ = poll(conn, 1)
    assert not prepare(conn, "optical", MECHANISM, day(9)).eligibility.eligible
    assert conn.scalar(select(func.count()).select_from(db.decisions)) == 0
    poll(conn, 2)
    packet = prepare(conn, "optical", MECHANISM, day(10))
    assert not prepare(
        conn, "optical", MECHANISM, day(10), Proposal(MECHANISM, ("invented",))
    ).eligibility.eligible
    assert replay_vote(conn, packet, VOTE, day(10), preview_notice=True) == "approved"
    assert replay_vote(conn, packet, VOTE, day(10)) == "stale_or_ineligible"
    poll(conn, 3, expected=checkpoint)
    assert conn.scalars(select(db.themes.c.status).order_by(db.themes.c.generation)).all() == [
        "approved",
        "suspended",
    ]
    assert conn.scalar(select(db.notices.c.status)) == "cancelled"
    assert conn.scalar(select(func.count()).select_from(db.events)) == 4
    assert conn.scalar(select(func.count()).select_from(db.decisions)) == 1
    assert (
        conn.scalar(
            select(db.events.c.attributes).where(
                db.events.c.commitment == "B1", db.events.c.revision == 1
            )
        )["amount"]
        == "12000000"
    )


def test_checkpoint_retry_mirrors_and_late_import(conn):
    original = document(1)
    gen, _ = poll(conn, 1)
    with pytest.raises(ValueError, match="stale"):
        poll(conn, 1)
    copies = [original.model_copy(update={"provider_key": str(i)}) for i in range(10)]
    with conn.begin_nested() as nested:
        capture(conn, "B", copies, now=day(10), start=day(9), expected=gen)
        nested.rollback()
    gen, status = capture(
        conn, "B", copies + [original], now=day(10), start=day(9), expected=gen, cursor="next"
    )
    assert status == ["reprint"] * 10 + ["duplicate"]
    gen, _ = capture(
        conn, "B", [], now=day(11), start=day(10), expected=gen, cursor="bad", complete=False
    )
    assert conn.scalar(select(db.checkpoints.c.cursor)) == "next"
    other = original.model_copy(update=dict(commitment="B2", provider_key="B2"))
    capture(conn, "B", [other], now=day(12), start=day(10), expected=gen)
    assert conn.scalar(select(func.count()).select_from(db.events)) == 2
    late = original.model_copy(update=dict(imported=True, commitment="old", provider_key="old"))
    capture(conn, "B", [late], now=day(13), start=day(1), job="import")
    assert not conn.scalar(
        text("SELECT count(*) FROM discovery_read_facts WHERE known_at=:t"), dict(t=day(13))
    )
    assert conn.scalar(select(func.count()).select_from(db.articles)) == 13


def test_shared_commitment_does_not_supply_a_third_event(conn):
    poll(conn, 0)
    poll(conn, 1)
    poll(conn, 2, commitment="A1")
    assert not prepare(conn, "optical", MECHANISM, day(10)).eligibility.eligible
    assert conn.scalar(select(func.count()).select_from(db.notices)) == 0


def test_renaming_and_resuming_cannot_override_a_veto_without_owner_restoration(conn):
    approve(conn)
    for action, version in (("revert", 1), ("pause", 2), ("resume", 2)):
        owner_action(
            conn,
            owner=7,
            sender=7,
            chat=7,
            mechanism=MECHANISM,
            now=day(11),
            action=action,
            expected=version,
        )
    renamed = prepare(conn, "optical", "Testing capacity for optical modules", day(12))
    assert not renamed.eligibility.eligible
    assert replay_vote(conn, renamed, VOTE, day(12), preview_notice=True) == "stale_or_ineligible"
    assert conn.scalar(select(func.count()).select_from(db.notices)) == 1
    assert conn.scalar(select(func.count()).select_from(db.decisions)) == 1
    fresh = prepare(conn, "optical", MECHANISM, day(12))
    assert replay_vote(conn, fresh, VOTE, day(12)) == "locked"
    assert replay_vote(conn, fresh, VOTE, day(12), restore_key=fresh.key) == "locked"
    assert (
        replay_vote(
            conn, fresh, VOTE, day(12), restore_key=fresh.key, restore_owner=(7, 7, 7)
        )
        == "restored"
    )
    assert conn.scalar(select(db.notices.c.status)) == "cancelled"


def test_unresolved_correction_cannot_be_third_confirmation(conn):
    poll(conn, 0)
    poll(conn, 1)
    poll(conn, 2, body="C amended optical volume testing in Q2 2026.")
    packet = prepare(conn, "optical", MECHANISM, day(10))
    assert not packet.eligibility.eligible


def test_dated_withdrawal_and_late_reprint_never_restore_positive(conn):
    approve(conn)
    prior = conn.scalar(
        text(
            "SELECT generation FROM discovery_checkpoints c "
            "JOIN discovery_source_policies p ON p.id=c.policy WHERE p.issuer='B'"
        )
    )
    gen, statuses = poll(conn, 3, expected=prior, body="On May 12, " + document(3).body)
    assert statuses == ["admitted"]
    assert conn.scalar(select(db.notices.c.status)) == "cancelled"
    old = document(1).model_copy(update={"provider_key": "late", "observed_at": day(13)})
    _, statuses = capture(conn, "B", [old], start=day(12), now=day(13), expected=gen)
    assert statuses == ["reprint"]
    assert conn.scalars(
        select(db.events.c.validity)
        .where(db.events.c.commitment == "B1")
        .order_by(db.events.c.revision)
    ).all() == ["active", "withdrawn"]
    assert not prepare(conn, "optical", MECHANISM, day(14)).eligibility.eligible
