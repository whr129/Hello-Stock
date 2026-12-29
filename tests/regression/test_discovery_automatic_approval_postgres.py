"""Prepared production boundary against isolated evidence and an injected recording."""

import json
from dataclasses import replace
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
import test_discovery_proposals_postgres as fixtures
from sqlalchemy import select
from test_alert_storage_postgres import URL
from test_discovery_proposals_postgres import PRODUCT, recorded
from test_discovery_walkthrough_postgres import day

from news_agent.alerts.openai_decision import OPENAI_DECISION_MODEL
from news_agent.discovery import models as db
from news_agent.discovery.automatic_approval import approve_product
from news_agent.discovery.budget import ProviderBudget
from news_agent.discovery.provider import Pricing
from news_agent.discovery.publication import owner_action, revoke

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
sessions = fixtures.sessions
BUDGET = ProviderBudget("production", Decimal(5), True, "news_agent_alert_tests")
PRICE = Pricing(
    OPENAI_DECISION_MODEL,
    "isolated-reviewed-test",
    day(1),
    day(20),
    Decimal("0.1"),
    Decimal(0),
    Decimal("0.025"),
)


async def run(sessions, respond, *, at=10, **kwargs):
    return await approve_product(
        sessions,
        PRODUCT,
        expected_epoch=1,
        pricing=PRICE,
        respond=respond,
        clock=lambda: day(at),
        **kwargs,
    )


async def test_disabled_budget_and_three_issuer_approval_without_notices(sessions):
    respond = AsyncMock(side_effect=recorded)
    assert await run(sessions, respond) == "disabled"
    assert await run(sessions, respond, budget=replace(BUDGET, authorized=Decimal(6))) == (
        "invalid_allowance"
    )
    respond.assert_not_called()
    assert await run(sessions, respond, budget=BUDGET) == "approved"
    assert await run(sessions, respond, budget=BUDGET) == "already_decided"
    assert respond.await_count == 1
    async with sessions.begin() as session:
        assert await session.scalar(select(db.notices.c.status)) is None
        assert await session.scalar(select(db.reservations.c.status)) == "settled"
        assert (
            await session.scalar(select(db.reservations.c.ledger)) == "provider:production:2026-05"
        )
        await (await session.connection()).run_sync(
            lambda conn: owner_action(
                conn,
                owner=7,
                sender=7,
                chat=7,
                mechanism=PRODUCT + " commercial milestones",
                now=day(10),
                action="revert",
                expected=1,
            )
        )
    assert await run(sessions, respond, budget=BUDGET) == "locked"
    assert respond.await_count == 1


@pytest.mark.parametrize("error", ["low", "conflict", "low_shared", "low_contradiction"])
async def test_insufficient_vote_cannot_approve(sessions, error):
    async def respond(request):
        payload = json.loads(recorded(request, error))
        del payload["status"]
        return json.dumps(payload).encode()

    assert await run(sessions, respond, budget=BUDGET) == "vote_held"
    async with sessions.begin() as session:
        assert await session.scalar(select(db.themes.c.status)) is None
        assert await session.scalar(select(db.notices.c.status)) is None


@pytest.mark.parametrize("when", ["before", "during"])
async def test_permission_withdrawal_prevents_approval(sessions, when):
    async def withdraw():
        async with sessions.begin() as session:
            await (await session.connection()).run_sync(revoke, "A", day(10))

    async def respond(request):
        await withdraw()
        return recorded(request)

    transport = AsyncMock(side_effect=respond)
    if when == "before":
        await withdraw()
    assert await run(sessions, transport, budget=BUDGET) == (
        "ineligible" if when == "before" else "stale"
    )
    assert transport.await_count == (when == "during")
    async with sessions.begin() as session:
        assert await session.scalar(select(db.themes.c.status)) is None
        assert await session.scalar(select(db.notices.c.status)) is None


async def test_uncertain_call_is_not_repeated_on_later_poll(sessions):
    respond = AsyncMock(side_effect=lambda request: recorded(request, "missing_usage"))
    assert await run(sessions, respond, budget=BUDGET) == "unknown"
    assert await run(sessions, respond, at=11, budget=BUDGET) == "duplicate"
    assert respond.await_count == 1
    async with sessions.begin() as session:
        assert await session.scalar(select(db.themes.c.status)) is None
        assert await session.scalar(select(db.reservations.c.status)) == "unknown"


async def test_expired_evidence_holds_without_provider(sessions):
    respond = AsyncMock(side_effect=recorded)
    assert (
        await approve_product(
            sessions,
            PRODUCT,
            expected_epoch=1,
            pricing=PRICE,
            respond=respond,
            clock=lambda: day(10).replace(month=7),
            budget=BUDGET,
        )
        == "unsupported_or_contradicted"
    )
    respond.assert_not_called()
