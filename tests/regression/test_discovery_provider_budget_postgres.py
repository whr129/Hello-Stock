"""Runtime ledger accounting against an isolated disposable table and fake provider."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema
from test_alert_storage_postgres import URL, safe_url

from news_agent.discovery.budget import (
    Attempt,
    FixtureBudget,
    ProviderBudget,
    reserve_fixture,
    reserve_provider,
    settle_provider,
)

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_runtime_limits_and_unknown_calls_survive_rollover():
    schema = "fixture_" + uuid4().hex
    engine = create_async_engine(safe_url())
    sessions = async_sessionmaker(engine)
    budget = ProviderBudget("production", Decimal(5), True, "news_agent_alert_tests")
    first = Attempt("approval", "packet", "rights", "reviewed", "v1", Decimal(3))
    second = replace(first, digest="another")
    old = datetime(2026, 12, 31, 23, tzinfo=UTC)
    new = datetime(2027, 1, 1, tzinfo=UTC)

    async def reserve(request=first, at=old, selected=budget, worker="production"):
        async with sessions.begin() as session:
            await session.execute(text(f"SET LOCAL search_path TO {schema}"))
            return await reserve_provider(session, selected, request, worker=worker, now=at)

    async def settle(actual, reconciled=False, request=first):
        async with sessions.begin() as session:
            await session.execute(text(f"SET LOCAL search_path TO {schema}"))
            return await settle_provider(
                session, budget, request, actual=actual, reconciled=reconciled
            )

    try:
        async with sessions.begin() as session:
            await session.execute(CreateSchema(schema))
            await session.execute(
                text(
                    f"CREATE TABLE {schema}.discovery_reservations "
                    "(LIKE public.discovery_reservations INCLUDING ALL)"
                )
            )
        assert await reserve(selected=replace(budget, launch_approved=False)) == "disabled"
        assert await reserve(selected=replace(budget, authorized=Decimal(6))) == "invalid_allowance"
        assert await reserve(worker="evaluation") == "wrong_worker"
        with pytest.raises(PermissionError):
            await reserve(selected=replace(budget, database="another_database"))
        assert await reserve(replace(first, policy="discovery-fixture-v2")) == "fixture_policy"
        assert await reserve(replace(first, purpose="judge")) == "invalid_purpose"
        assert sorted(await asyncio.gather(reserve(), reserve())) == ["duplicate", "reserved"]
        # A reserved attempt may already have reached the provider before a worker dies.
        assert await reserve(second) == "unreconciled"
        assert await settle(None) == "unknown"
        assert await reserve(second, at=new) == "unreconciled"
        assert await settle(Decimal(3)) == "unchanged"
        assert await settle(Decimal(3), reconciled=True) == "settled"
        assert await reserve(second) == "limit"
        assert await reserve(second, at=new) == "reserved"
        assert await reserve(at=new) == "duplicate"
        async with sessions.begin() as session:
            await session.execute(text(f"SET LOCAL search_path TO {schema}"))
            # An independent fixture reservation never shares a provider balance or key.
            assert (
                await reserve_fixture(
                    session,
                    FixtureBudget("production", Decimal(5), True),
                    first,
                    worker="production",
                    now=old,
                )
                == "reserved"
            )
            assert (
                await reserve_provider(
                    session,
                    ProviderBudget("evaluation", Decimal(10), True, budget.database),
                    replace(first, purpose="judge", maximum=Decimal(8)),
                    worker="evaluation",
                    now=old,
                )
                == "reserved"
            )
        assert await settle(Decimal(3), request=second) == "settled"
        third = replace(first, digest="third", maximum=Decimal(1))
        assert await reserve(third, at=new) == "reserved"
        assert await settle(Decimal(1), request=third) == "settled"
        optional = replace(third, digest="optional", purpose="assessment")
        assert await reserve(optional, at=new) == "required_only"
        fourth = replace(third, digest="fourth")
        assert await reserve(fourth, at=new) == "reserved"
        assert await settle(Decimal(2), request=fourth) == "overrun"
        assert await reserve(fourth, at=new) == "duplicate"
        assert await reserve(optional, at=new.replace(month=2)) == "unreconciled"
    finally:
        async with sessions.begin() as session:
            await session.execute(DropSchema(schema, cascade=True))
        await engine.dispose()
