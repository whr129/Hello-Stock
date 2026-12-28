"""Run against explicitly disposable local pgvector with no corpus table grants."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_alert_storage_postgres import URL, safe_url

from news_agent.discovery.dedup import Record, postgres_match


@pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
async def test_rank_authorized_anchors_in_postgresql() -> None:
    now = datetime(2026, 5, 10, tzinfo=UTC)
    x, y = (1.0, 0.0) + (0.0,) * 1534, (0.0, 1.0) + (0.0,) * 1534
    original = Record(
        "supplier",
        "Test equipment orders",
        "B",
        "tester",
        "Q2",
        "order",
        now,
        buyer="D",
        commitment_id="line-5",
        vector=x,
        model="x",
        embedded_at=now,
    )
    paraphrase = replace(original, key="press", text="Analyzer bookings")
    distractors = [replace(original, key=f"other{i}", buyer=str(i), vector=y) for i in range(12)]
    corpus = [*distractors, original, replace(original, key="revoked", permitted=False)]
    engine = create_async_engine(safe_url())
    try:
        async with async_sessionmaker(engine).begin() as session:
            await session.execute(text("SET TRANSACTION READ ONLY"))
            assert (await postgres_match(session, paraphrase, corpus, mode="B")).key is None
            hybrid = await postgres_match(session, paraphrase, corpus, limit=1)
            assert hybrid.key == "supplier"
            assert hybrid.candidates == ("supplier",)
            lexical = await postgres_match(
                session, replace(paraphrase, vector=None, text="Equipment order"), [original]
            )
            assert lexical.fallback and lexical.key == "supplier"
            assert (await postgres_match(session, paraphrase, [corpus[-1]])).key is None
    finally:
        await engine.dispose()


@pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
async def test_shared_cost_ledger_contention_and_rollover() -> None:
    import asyncio
    from decimal import Decimal
    from uuid import uuid4

    from sqlalchemy.schema import CreateSchema, DropSchema

    from news_agent.discovery.budget import Attempt, FixtureBudget, reserve_fixture, settle_fixture

    schema = "fixture_" + uuid4().hex
    engine = create_async_engine(safe_url())
    sessions = async_sessionmaker(engine)
    budget = FixtureBudget("production", Decimal("5"), launch_approved=True)
    now = datetime(2026, 12, 31, 23, tzinfo=UTC)
    later = datetime(2027, 1, 1, 0, tzinfo=UTC)
    first = Attempt("approval", "payload", "rights", "fixture", "v1", Decimal("3"))
    other = replace(first, purpose="proposal")
    final = replace(first, digest="payload2", maximum=Decimal("5"))

    async def reserve(request: Attempt, at: datetime = now) -> str:
        async with sessions.begin() as session:
            await session.execute(text(f"SET LOCAL search_path TO {schema}"))
            return await reserve_fixture(session, budget, request, worker="production", now=at)

    async def settle(actual: Decimal | None, *, reconciled: bool = False) -> str:
        async with sessions.begin() as session:
            await session.execute(text(f"SET LOCAL search_path TO {schema}"))
            return await settle_fixture(
                session, "production", first, actual=actual, reconciled=reconciled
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
        try:
            assert sorted(await asyncio.gather(reserve(first), reserve(first))) == [
                "duplicate",
                "reserved",
            ]
            assert await reserve(other) == "limit"
            assert await settle(None) == "unknown"
            assert await reserve(other, later) == "unreconciled"
            assert await settle(Decimal("1")) == "unchanged"
            assert await settle(Decimal("1"), reconciled=True) == "settled"
            assert await reserve(first, later) == "duplicate"
            assert sorted(await asyncio.gather(reserve(other, later), reserve(final, later))) == [
                "limit",
                "reserved",
            ]
        finally:
            async with sessions.begin() as session:
                await session.execute(DropSchema(schema, cascade=True))
    finally:
        await engine.dispose()
