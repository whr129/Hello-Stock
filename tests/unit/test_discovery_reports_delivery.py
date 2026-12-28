"""Simulated provider receipts. No live Telegram adapter or private records."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa

from news_agent.discovery.approval import Theme, Transition
from news_agent.discovery.delivery import (
    PrivateInbox,
    outbox,
    owners,
    ratings,
    receipts,
    review_periods,
)
from news_agent.discovery.reports import ReportRequest, run_report
from news_agent.evaluation.discovery.monitoring import (
    WeekAudit,
    monthly_text,
    synthetic_rows,
    weekly_text,
)

NOW = datetime(2026, 1, 5, 23, tzinfo=UTC)
EXPIRY = NOW + timedelta(days=2)
OWNER = PrivateInbox(15)
AUTH = {"sender": 15, "chat": 15}
ALL = frozenset({"approval", "daily", "weekly"})


@pytest.fixture
def db() -> Iterator[sa.Connection]:
    engine = sa.create_engine("sqlite://")
    with engine.connect() as conn:
        for table in owners, outbox, receipts, review_periods, ratings:
            table.create(conn)
        OWNER.configure(conn, **AUTH)
        conn.commit()
        yield conn
    engine.dispose()


def notice(n: int) -> Transition:
    return Transition(Theme(f"F{n}", 1, "approved", "fixture", ("A", "B", "C")), "approved", True)


def request(now: datetime = NOW, skill: str = "weekly-review") -> ReportRequest:
    return ReportRequest(skill=skill, start=now - timedelta(days=7), end=now, trigger="scheduled")


def item(n: int) -> dict:
    return {
        "id": f"Item-{n}",
        "title": f"Case {n}",
        "refs": [f"event.{n}@1.fact"],
        "risk": "Correction pending",
        "question": "What changed?",
        "eligible": True,
    }


async def lookup(tool: str, args: dict) -> dict:
    data = {
        "read_pin": "X",
        "status": "ok",
        "corrections_complete": True,
        "items": [],
        "corrections": [],
    }
    if tool == "get_changes":
        return data | {"corrections": [item(i) for i in range(4)]}
    if tool == "search_evidence":
        assert args["references"] == ["event.3@1.fact"]
        return data | {"items": [item(3)]}
    return data | {"items": [item(4)]}


async def test_approval_burst_reversal_and_pause(db: sa.Connection) -> None:
    assert not OWNER.notice(db, notice(1), now=NOW, expires=EXPIRY)
    with pytest.raises(PermissionError):
        OWNER.configure(db, sender=15, chat=16, enabled=ALL)
    OWNER.configure(db, **AUTH, enabled=ALL)
    intents = []
    for n in range(20):
        intents.append(OWNER.notice(db, notice(n), now=NOW, expires=EXPIRY))
        assert not OWNER.notice(db, notice(n), now=NOW, expires=EXPIRY)
    assert None not in intents and len(set(intents)) == 20
    assert not OWNER.claim(db, NOW, quiet=True, revalidate=lambda _: True)
    daily = request(skill="daily-research")
    day = await run_report(daily, lookup)
    assert not OWNER.summary(db, daily, day, expires=EXPIRY)  # Monday rolls into weekly
    review = request()
    weekly = await run_report(review, lookup)
    first = OWNER.summary(db, review, weekly, expires=EXPIRY)
    db.commit()
    preview = OWNER.claim(db, NOW, revalidate=lambda _: True)
    assert preview and preview.intent == first
    assert preview.text.count("Correction —") == 4
    db.commit()
    assert OWNER.reconcile(db, preview, now=NOW, message=1)
    OWNER.configure(db, **AUTH, paused=True, enabled=ALL)
    assert not OWNER.claim(db, NOW, revalidate=lambda _: True)
    OWNER.cancel(db, intents[1])
    OWNER.configure(db, **AUTH, enabled=ALL)
    # A second supporting claim lost permission before dispatch.
    count = 0
    while preview := OWNER.claim(db, NOW, revalidate=lambda p: "F2" not in p["refs"]):
        count += 1
        assert OWNER.reconcile(db, preview, now=NOW, message=count + 1)
    assert count == 18
    assert (
        db.scalar(
            sa.select(sa.func.count()).select_from(outbox).where(outbox.c.status == "cancelled")
        )
        == 2
    )


async def test_weekly_metrics_receipts_and_private_replies(db: sa.Connection) -> None:
    OWNER.configure(db, **AUTH, enabled=ALL)
    review = request()
    weekly = await run_report(review, lookup)
    audit = weekly_text(
        WeekAudit(
            monday=date(2025, 12, 29),
            expected=5,
            failed=0,
            eligible=2,
            approved=1,
            missed=1,
            withdrawn=0,
            unrated=1,
        )
    )
    outcome = monthly_text(synthetic_rows(), "2025-12")
    monthly = {"2025-12": outcome, "2026-01": "unclosed month"}
    key = OWNER.summary(db, review, weekly, expires=EXPIRY, weekly=audit, monthly=monthly)
    assert key and not OWNER.summary(db, review, weekly, expires=EXPIRY)
    db.commit()
    preview = OWNER.claim(db, NOW, revalidate=lambda _: True)
    assert preview and audit in preview.text and outcome in preview.text
    assert "unclosed month" not in preview.text
    db.commit()  # Simulate lost acknowledgement and process restart.
    other = PrivateInbox(15)
    assert not other.claim(db, NOW, revalidate=lambda _: True)
    assert other.baseline(db, "weekly") is None
    with pytest.raises(PermissionError):
        other.rate(db, **AUTH, message=3, item="Item-3", label="useful")
    assert other.reconcile(db, preview, now=NOW, message=3)
    assert not other.reconcile(db, preview, now=NOW, message=4)
    assert other.baseline(db, "weekly") == NOW
    assert other.baseline(db, "daily") is None
    assert other.baseline(db, "weekly", zone="Europe/London") is None
    args = {"start": NOW, "end": EXPIRY, "message": 3}
    with pytest.raises(PermissionError):
        other.followup(db, sender=15, chat=55, **args)
    with pytest.raises(PermissionError):
        other.followup(db, sender=16, chat=15, **args)
    ambiguous = other.followup(db, **AUTH, **args)
    assert (await run_report(ambiguous, lookup)).status == "clarify"
    exact = other.followup(db, **AUTH, **args, item="Item-3")
    answer = await run_report(exact, lookup)
    assert answer.status == "complete" and "Case 3" in answer.text
    assert "owner" not in answer.calls[0]["args"]
    assert not other.summary(db, exact, answer, expires=EXPIRY)

    async def revoked(tool: str, args: dict) -> dict:
        return {"status": "denied"}

    assert (await run_report(exact, revoked, local=lookup)).status == "denied"

    for label, expected in [("useful", True), ("already_knew", False), ("factual_error", True)]:
        assert other.rate(db, **AUTH, message=3, item="Item-3", label=label) == expected
    assert not other.rate(db, **AUTH, message=3, item="unknown", label="useful")
    assert db.scalar(sa.select(owners.c.reviewed_at)) is None
    other.save_review(db, **AUTH, at=NOW)
    assert db.scalar(sa.select(owners.c.reviewed_at)) is not None

    for i in range(1, 7):
        when = NOW + timedelta(weeks=i)
        req = request(when)
        assert other.summary(
            db,
            req,
            await run_report(req, lookup),
            expires=when + timedelta(days=1),
            monthly={"2025-12": outcome},
        )
        later = other.claim(db, when, revalidate=lambda _: True)
        assert later and outcome not in later.text
        assert other.reconcile(db, later, now=when, message=i + 4)
    assert db.scalar(sa.select(sa.func.count()).select_from(receipts)) == 7
    assert db.scalar(sa.select(sa.func.count()).select_from(review_periods)) == 1


async def test_quiet_period_and_known_presend_failure(db: sa.Connection) -> None:
    async def empty(tool: str, args: dict) -> dict:
        return {
            "read_pin": "X",
            "status": "ok",
            "corrections_complete": True,
            "items": [],
            "corrections": [],
        }

    OWNER.configure(db, **AUTH, enabled=ALL)
    req = request()
    assert not OWNER.summary(db, req, await run_report(req, empty), expires=EXPIRY)
    assert OWNER.notice(db, notice(5), now=NOW, expires=EXPIRY)
    failed = OWNER.claim(db, NOW, revalidate=lambda _: True)
    assert failed and OWNER.reconcile(db, failed, now=NOW, known_unsent=True)
    assert not OWNER.claim(db, NOW, revalidate=lambda _: True)
    again = OWNER.claim(db, NOW + timedelta(minutes=1), revalidate=lambda _: True)
    assert again and again.attempt != failed.attempt
    assert not OWNER.reconcile(db, failed, now=NOW, message=1)
    assert OWNER.reconcile(db, again, now=NOW, message=2)
    assert OWNER.notice(db, notice(6), now=NOW, expires=EXPIRY)
    assert not OWNER.claim(db, EXPIRY, revalidate=lambda _: True)


async def test_authorized_partial_corrections_do_not_advance_summary_baseline(db):
    async def outage(tool, args):
        assert tool == "get_changes"
        return dict(
            status="partial",
            gaps=["incomplete_coverage"],
            corrections=[item(1)],
            items=[],
            read_pin="X",
            corrections_complete=True,
        )

    OWNER.configure(db, **AUTH, enabled=ALL)
    review = request()
    report = await run_report(review, outage)
    assert report.status == "partial"
    assert OWNER.summary(db, review, report, expires=EXPIRY, weekly="Unrelated weekly")
    preview = OWNER.claim(
        db, NOW, revalidate=lambda payload: payload["refs"] == {"Item-1": ["event.1@1.fact"]}
    )
    assert preview and preview.text.startswith("Correction") and "Unrelated" not in preview.text
    assert OWNER.reconcile(db, preview, now=NOW, message=55)
    assert OWNER.baseline(db, "weekly") is None
