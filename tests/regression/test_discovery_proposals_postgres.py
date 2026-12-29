"""No-hint fixture replay. Roll back every case in the dedicated local database."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_alert_storage_postgres import URL, safe_url
from test_discovery_walkthrough_postgres import PACK, day, document, poll

from news_agent.discovery import models as db
from news_agent.discovery.budget import FixtureBudget
from news_agent.discovery.coverage import Policy, Roster
from news_agent.discovery.proposals import discover_fixture
from news_agent.discovery.publication import owner_action, revoke
from news_agent.discovery.writer import register

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
BUDGET = FixtureBudget("evaluation", Decimal(1), True)
PRODUCT = "cryogenic coupler"


def populate(conn):
    policies = [
        Policy(
            source=i,
            issuer=i,
            publisher=f"Fictional {i}",
            host=f"{i.lower()}.invalid",
            path="/releases/",
            rights_ref="fixture-only",
            valid_from=PACK["effective"],
            expires=datetime(2099, 1, 1, tzinfo=UTC),
            uses={"fetch", "store", "index", "model", "quote"},
            quote_limit=250,
        )
        for i in "ABC"
    ]
    roster = Roster(
        version="unseeded",
        effective=PACK["effective"],
        companies=PACK["companies"][:3],
        sources=policies,
    )
    register(conn, roster, day(1))
    for i in range(3):
        assert poll(conn, i, product=PRODUCT, body=document(i).body.replace("optical", PRODUCT))[
            1
        ] == ["admitted"]


@pytest.fixture
async def sessions():
    engine = create_async_engine(safe_url())
    try:
        async with engine.connect() as conn, conn.begin() as root:
            # Child session commits release savepoints, never this guarded root transaction.
            epoch = await conn.scalar(text("SELECT public.switch_theme_writer(0, 'discovery')"))
            await conn.execute(
                text("SELECT public.acquire_discovery_theme_lease(:epoch, 'private', 'off')"),
                {"epoch": epoch},
            )
            await conn.run_sync(populate)
            yield async_sessionmaker(conn, join_transaction_mode="create_savepoint")
            await root.rollback()
    finally:
        await engine.dispose()


def recorded(request, error=None, *, count=3):
    state = json.loads(request.body["input"])
    assert state["product"] == PRODUCT
    assert len(state["events"]) == count
    assert all(PRODUCT in e["excerpt"] for e in state["events"])
    assert "owner" not in state and "rights_ref" not in state
    payload = dict(
        model=request.body["model"],
        status="completed",
        usage={"input_tokens": 700, "output_tokens": 100},
    )
    if error == "missing_usage":
        del payload["usage"]
    if request.path == "/v1/responses":
        assert request.body["store"] is False
        assert request.body["text"]["format"]["strict"] is True
        refs = [e["event_id"] for e in state["events"]]
        change = state["allowed_changes"][0]
        item = dict(
            name=f"{state['product']} {change}", change=change, supporting=refs, opposing=[]
        )
        if error == "invented":
            refs[0] = "invented"
        if error == "drop":
            refs.pop()
        if error == "unsupported":
            item.update(name="Guaranteed gains", change="Guaranteed gains")
        if error == "stance":
            item["opposing"].append(refs.pop())
        value = json.dumps({"proposal": None if error == "abstain" else item})
        content = (
            {"type": "refusal"} if error == "refuse" else {"type": "output_text", "text": value}
        )
        payload.update(output=[{"type": "message", "role": "assistant", "content": [content]}])
    else:
        assert request.path == "/v1/decisions"
        assert set(state["independent"]) == set(state["supporting"])
        assert not state["opposing"]
        answers = []
        for question in request.body["questions"]:
            name = question["name"]
            values = [c["value"] for c in question["choices"]]
            choice = {"verdict": "approve", "shared": "yes", "contradiction": "no"}[name]
            if error == "conflict" and name == "contradiction":
                choice = "yes"
            answers.append(
                dict(
                    name=name,
                    type="choice",
                    choice=choice,
                    confidence=0.88 if error in {"low", f"low_{name}"} else 0.97,
                    probabilities=[dict(value=v, probability=int(choice == v)) for v in values],
                )
            )
        if error == "inconsistent":
            answers[0]["choice"] = "reject"
        if error == "refused_vote":
            answers[0]["type"] = "refusal"
        payload.update(answers=answers)
    return json.dumps(payload).encode()


async def run(sessions, respond, *, at=10, budget=BUDGET):
    return await discover_fixture(sessions, clock=lambda: day(at), respond=respond, budget=budget)


async def test_unseeded_approval_charged_once(sessions):
    respond = AsyncMock(side_effect=recorded)
    assert await discover_fixture(sessions, clock=lambda: day(10), respond=respond) == ["disabled"]
    assert await run(sessions, respond, at=9) == ["ineligible"]
    assert await run(
        sessions, respond, budget=FixtureBudget("evaluation", Decimal("0.000001"), True)
    ) == ["limit"]
    respond.assert_not_called()
    assert await run(sessions, respond) == ["approved"]
    assert await run(sessions, respond, at=11) == ["already_decided"]
    assert respond.await_count == 2
    async with sessions.begin() as session:
        assert (
            await session.scalar(select(db.themes.c.mechanism))
            == PRODUCT + " commercial milestones"
        )
        assert await session.scalar(select(db.notices.c.status)) is None
        assert set(await session.scalars(select(db.exposure.c.issuer))) == set("ABC")
        assert dict(
            (
                await session.execute(select(db.reservations.c.purpose, db.reservations.c.actual))
            ).all()
        ) == {"proposal": Decimal("0.00044"), "approval": Decimal("0.00007")}


@pytest.mark.parametrize(
    "error,status,calls",
    [
        ("missing_usage", "unknown", 1),
        ("refuse", "invalid_proposal", 1),
        ("abstain", "abstained", 1),
        ("invented", "invalid_references", 1),
        ("drop", "invalid_references", 1),
        ("stance", "invalid_references", 1),
        ("unsupported", "invalid_proposal", 1),
        ("refused_vote", "invalid_vote", 2),
        ("inconsistent", "invalid_vote", 2),
        ("low", "vote_held", 2),
        ("low_shared", "vote_held", 2),
        ("low_contradiction", "vote_held", 2),
        ("conflict", "vote_held", 2),
    ],
)
async def test_held_and_duplicate(sessions, error, status, calls):
    respond = AsyncMock(side_effect=lambda req: recorded(req, error))
    assert await run(sessions, respond) == [status]
    assert await run(sessions, respond, at=11) == [
        "already_decided" if status == "vote_held" else "duplicate"
    ]
    assert respond.await_count == calls
    async with sessions.begin() as session:
        assert await session.scalar(select(db.themes.c.status)) is None
        assert (
            list(await session.scalars(select(db.reservations.c.status)))
            == ["unknown" if error == "missing_usage" else "settled"] * calls
        )


@pytest.mark.parametrize("stage", ["/v1/responses", "/v1/decisions"])
@pytest.mark.parametrize("action", ["revoke", "pause", "edit", "revision"])
async def test_flight_rechecks_and_keeps_cost(sessions, stage, action):
    def mutate(conn):
        if action == "revoke":
            revoke(conn, "A", day(10))
        elif action == "pause":
            for control in ("pause", "resume"):
                owner_action(
                    conn,
                    owner=7,
                    sender=7,
                    chat=7,
                    mechanism="any",
                    now=day(10),
                    action=control,
                    expected=0,
                )
        elif action == "revision":
            checkpoint = conn.scalar(
                select(db.checkpoints.c.generation)
                .join(db.policies, db.policies.c.id == db.checkpoints.c.policy)
                .where(db.policies.c.source == "C")
            )
            assert poll(
                conn,
                2,
                expected=checkpoint,
                product=PRODUCT,
                body=f"C commissioned a new {PRODUCT} test stand in Q2 2026.",
            )[1] == ["admitted"]
        else:
            conn.execute(db.policies.update().values(quote_limit=240))

    async def respond(request):
        if request.path == stage:
            async with sessions.begin() as session:
                await (await session.connection()).run_sync(mutate)
        return recorded(request)

    assert await run(sessions, respond) == ["stale"]
    async with sessions.begin() as session:
        assert await session.scalar(select(db.themes.c.status)) is None
        assert list(await session.scalars(select(db.reservations.c.status))) == ["settled"] * (
            1 if stage == "/v1/responses" else 2
        )


async def test_owner_veto_prevents_another_attempt(sessions):
    respond = AsyncMock(side_effect=recorded)
    assert await run(sessions, respond) == ["approved"]
    async with sessions.begin() as session:
        await (await session.connection()).run_sync(
            owner_action,
            owner=7,
            sender=7,
            chat=7,
            mechanism=PRODUCT + " commercial milestones",
            now=day(11),
            action="revert",
            expected=1,
        )
    assert await run(sessions, respond, at=11) == ["locked"]
    assert respond.await_count == 2


async def test_model_permission_and_ambiguous_time_fail_closed(sessions):
    respond = AsyncMock(side_effect=recorded)
    async with sessions.begin() as session:
        await session.execute(db.articles.update().values(precision="day"))
    assert await run(sessions, respond) == []
    async with sessions.begin() as session:
        await session.execute(db.articles.update().values(precision="instant"))
        await session.execute(
            db.policies.update()
            .where(db.policies.c.source == "B")
            .values(uses=["fetch", "store", "index", "quote"])
        )
    assert await run(sessions, respond) == ["ineligible"]
    respond.assert_not_called()


async def test_timeout_stops_distinct_followup_attempt(sessions):
    respond = AsyncMock(side_effect=TimeoutError)
    assert await run(sessions, respond) == ["unknown"]
    async with sessions.begin() as session:
        await session.execute(db.policies.update().values(quote_limit=245))
    assert await run(sessions, respond, at=11) == ["unreconciled"]
    respond.assert_awaited_once()


async def test_coarse_date_cannot_hide_a_conflict_from_three_positives(sessions):
    respond = AsyncMock(side_effect=recorded)
    async with sessions.begin() as session:
        checkpoint = await session.scalar(
            select(db.checkpoints.c.generation)
            .join(db.policies, db.policies.c.id == db.checkpoints.c.policy)
            .where(db.policies.c.source == "C")
        )
        assert (
            await (await session.connection()).run_sync(
                poll,
                2,
                expected=checkpoint,
                provider_key="C2",
                commitment="C2",
                precision="day",
                product=PRODUCT,
                body=f"C delayed {PRODUCT} orders in Q2 2026.",
            )
        )[1] == ["admitted"]
    assert await run(sessions, respond) == ["ambiguous_or_contradicted"]
    respond.assert_not_called()


def capture_update(conn, index: int, body: str, **changes):
    checkpoint = conn.scalar(
        select(db.checkpoints.c.generation)
        .join(db.policies, db.policies.c.id == db.checkpoints.c.policy)
        .where(db.policies.c.source == document(index).origin)
    )
    assert poll(conn, index, expected=checkpoint, product=PRODUCT, body=body, **changes)[1] == [
        "admitted"
    ]


async def test_every_voted_disclosure_must_be_tracked_for_withdrawal(sessions):
    respond = AsyncMock()
    async with sessions.begin() as session:
        await (await session.connection()).run_sync(
            capture_update,
            2,
            f"C received {PRODUCT} orders in Q2 2026.",
            provider_key="C2",
            commitment="C2",
        )
    assert await run(sessions, respond) == ["untracked_support"]
    async with sessions.begin() as session:
        await (await session.connection()).run_sync(
            capture_update,
            2,
            f"C withdrew {PRODUCT} orders in Q2 2026.",
            provider_key="C2",
            commitment="C2",
            observed_at=day(11),
            published_at=day(11),
        )
    assert await run(sessions, respond, at=12) == ["unsupported_or_contradicted"]
    respond.assert_not_called()
    async with sessions.begin() as session:
        assert await session.scalar(select(db.themes.c.status)) is None
        assert await session.scalar(select(db.reservations.c.id)) is None


@pytest.mark.parametrize("stage", ["/v1/responses", "/v1/decisions"])
@pytest.mark.parametrize(
    "field,tokens",
    [
        ("input_tokens", 10**17),
        ("input_tokens", 10**40),
        ("output_tokens", 10**16),
        ("output_tokens", 10**40),
    ],
)
async def test_unrepresentable_usage_stops_distinct_requests(sessions, stage, field, tokens):
    def replay(request):
        payload = json.loads(recorded(request))
        if request.path == stage:
            payload["usage"][field] = tokens
        return json.dumps(payload).encode()

    respond = AsyncMock(side_effect=replay)
    assert await run(sessions, respond) == ["unknown"]
    async with sessions.begin() as session:
        purpose = "proposal" if stage == "/v1/responses" else "approval"
        assert (
            await session.execute(
                select(db.reservations.c.status, db.reservations.c.actual).where(
                    db.reservations.c.purpose == purpose
                )
            )
        ).one() == ("unknown", None)
        assert await session.scalar(select(db.themes.c.status)) is None
        await session.execute(db.policies.update().values(quote_limit=245))
    assert await run(sessions, respond, at=11) == ["unreconciled"]
    assert respond.await_count == (1 if stage == "/v1/responses" else 2)


async def test_prototypes_do_not_establish_production(sessions):
    async with sessions.begin() as session:
        conn = await session.connection()
        for i, issuer in enumerate("ABC"):
            await conn.run_sync(
                capture_update,
                i,
                f"{issuer} shipped {PRODUCT} pre-production prototypes in Q2 2026.",
            )

    async def respond(request):
        state = json.loads(request.body["input"])
        assert state["allowed_changes"] == ["shipments"]
        payload = json.loads(recorded(request))
        content = payload["output"][0]["content"][0]
        result = json.loads(content["text"])
        result["proposal"].update(
            name=f"{PRODUCT} production activity", change="production activity"
        )
        content["text"] = json.dumps(result)
        return json.dumps(payload).encode()

    assert await run(sessions, respond) == ["invalid_proposal"]


async def test_preloaded_withdrawal_prevents_historical_approval(sessions):
    async with sessions.begin() as session:
        await (await session.connection()).run_sync(
            capture_update,
            2,
            f"C withdrew {PRODUCT} orders in Q2 2026.",
            observed_at=day(11),
            published_at=day(11),
        )
    respond = AsyncMock()
    assert await run(sessions, respond, at=10) == ["incomplete_census"]
    respond.assert_not_called()
