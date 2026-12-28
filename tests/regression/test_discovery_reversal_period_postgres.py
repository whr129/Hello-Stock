"""A new period alone cannot prove that an earlier disclosure was withdrawn."""

from dataclasses import replace

import pytest
from sqlalchemy import func, select
from test_alert_storage_postgres import URL
from test_discovery_walkthrough_postgres import (  # noqa: F401
    MECHANISM,
    VOTE,
    approve,
    conn,
    day,
    document,
    poll,
)

from news_agent.discovery import models as db
from news_agent.discovery.dedup import Record, match, postgres_match_sync
from news_agent.discovery.publication import prepare, replay_vote
from news_agent.discovery.writer import capture, fingerprint

pytestmark = pytest.mark.skipif(not URL, reason="Disposable PG required")


def _checkpoint(connection):
    return connection.scalar(
        select(db.checkpoints.c.generation)
        .join(db.policies, db.checkpoints.c.policy == db.policies.c.id)
        .where(db.policies.c.issuer == "B")
    )


def _states(connection):
    return connection.scalars(select(db.themes.c.status).order_by(db.themes.c.revision)).all()


@pytest.mark.parametrize("verb", ["withdrew", "cancelled", "corrected", "delayed"])
def test_same_disclosure_supersedes_order_even_if_period_changes(conn, verb):  # noqa: F811
    approve(conn)
    body = f"B {verb} optical production orders of $12m in Q3 2026."
    diagnostic = []
    gen, statuses = capture(
        conn,
        "B",
        [document(3).model_copy(update={"body": body})],
        start=day(11),
        now=day(12),
        expected=_checkpoint(conn),
        shadow=diagnostic,
    )
    # The pair matcher lacks the full revision history available to the writer.
    assert diagnostic[0].match.reason == "period_conflict"
    assert diagnostic[0].match.key is None
    assert statuses == ["admitted"]
    assert _states(conn) == ["approved", "suspended"]
    assert conn.scalar(select(db.notices.c.status)) == "cancelled"
    assert not prepare(conn, "optical", MECHANISM, day(13)).eligibility.eligible
    history = select(db.events).where(db.events.c.commitment == "B1").order_by(db.events.c.revision)
    old, new = conn.execute(history).all()
    assert new.previous == old.id and new.reason == "correction"
    assert (old.period, new.period) == ("Q2 2026", "Q3 2026")
    assert poll(conn, 3, expected=gen, body=body)[1] == ["duplicate"]
    assert _states(conn) == ["approved", "suspended"]


@pytest.mark.parametrize(
    "changes",
    [
        {"provider_key": "another"},
        {"url": "https://b.invalid/releases/another"},
        {"origin": "another"},
        {"published_at": day(6)},
        {"precision": "day"},
        {"body": "B received optical orders of $12m in Q3 2026."},
    ],
)
def test_no_automatic_link_on_period_mismatch_without_revision_proof(conn, changes):  # noqa: F811
    approve(conn)
    args = {"body": document(3).body.replace("Q2", "Q3")} | changes
    incoming = document(3).model_copy(update=args)
    _, statuses = capture(
        conn, "B", [incoming], start=day(11), now=day(12), expected=_checkpoint(conn)
    )
    assert statuses == ["unresolved"]
    assert conn.scalar(select(func.count()).select_from(db.events)) == 3
    assert conn.scalar(select(func.count()).select_from(db.articles)) == 3
    assert _checkpoint(conn) == conn.scalar(
        select(db.checkpoints.c.generation).where(~db.checkpoints.c.complete)
    )
    if "provider_key" in changes or "url" in changes:
        assert _states(conn) == ["approved", "suspended"]
        assert conn.scalar(select(db.notices.c.status)) == "cancelled"
    else:
        assert _states(conn) == ["approved"]


def test_id_alone_flags_period_for_review_without_linking(conn):  # noqa: F811
    old = Record("prior", "Order", "B", "optical", "Q2", "order", day(9), order_id="B1")
    new = replace(
        old, key="new", text="Withdrawn", action="withdrawal", period="Q3", known_at=day(12)
    )
    for run in (match, lambda *args, **kwargs: postgres_match_sync(conn, *args, **kwargs)):
        for mode in "ABCD":
            held = run(new, [old], mode=mode)
            assert held.kind == "unresolved" and held.key is None
            assert held.reason == "period_conflict"
            assert run(replace(new, order_id="different"), [old], mode=mode).kind == "distinct"
            assert run(replace(new, action="order"), [old], mode=mode).kind == "distinct"
            us = replace(old, order_scope="US")
            uk = replace(old, key="uk", order_scope="UK", period="Q3")
            assert run(uk, [us], mode=mode).kind == "distinct"


@pytest.mark.parametrize("source", ["B", "second"])
def test_outstanding_vote_cannot_bypass_unreconciled_revision(conn, source):  # noqa: F811
    if source == "second":
        first = (
            conn.execute(select(db.policies).where(db.policies.c.source == "B")).mappings().one()
        )
        conn.execute(
            db.policies.insert().values(
                dict(
                    first,
                    id=fingerprint(first["roster"], source),
                    source=source,
                    publisher="Fictional second",
                    host="second.invalid",
                )
            )
        )
    for index in range(3):
        poll(conn, index)
    pending = prepare(conn, "optical", MECHANISM, day(10))
    assert pending.eligibility.eligible
    incoming = document(3).model_copy(
        update={"body": document(3).body.replace("Q2", "Q3"), "provider_key": "another"}
    )
    gen, _ = capture(conn, "B", [incoming], start=day(11), now=day(12), expected=_checkpoint(conn))
    assert replay_vote(conn, pending, VOTE, day(12)) == "stale_or_ineligible"
    assert prepare(conn, "optical", MECHANISM, day(10)).eligibility.eligible
    # Neither a later poll nor a rewording of the old order repairs a missed interval.
    reworded = document(1).model_copy(
        update={
            "published_at": day(13),
            "observed_at": day(13),
            "body": "B reported optical orders of $12m in Q2 2026.",
        }
    )
    if source == "second":
        reworded = reworded.model_copy(
            update={"origin": source, "url": "https://second.invalid/releases/B1"}
        )
    latest, status = capture(
        conn, source, [reworded], start=day(12), now=day(13), expected=gen if source == "B" else 0
    )
    assert status == ["admitted"]
    assert not prepare(conn, "optical", MECHANISM, day(13)).eligibility.eligible
    capture(conn, "B", [], start=day(11), now=day(14), expected=latest if source == "B" else gen)
    assert prepare(conn, "optical", MECHANISM, day(14)).eligibility.eligible
    assert not prepare(conn, "optical", MECHANISM, day(12)).eligibility.eligible
