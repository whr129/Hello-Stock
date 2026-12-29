"""Theme cutover fences against the explicitly isolated PostgreSQL test database."""

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_alert_storage_postgres import URL, safe_url

from news_agent.discovery.ownership import acquire_lease

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
_LEGACY = ("themes", "theme_events", "theme_companies")
_DISCOVERY = ("discovery_theme_revisions", "discovery_theme_events", "discovery_theme_companies")
_TABLES = _LEGACY + _DISCOVERY


async def _check_mutations(session, tables, *, allowed):
    for table in tables:
        column = await session.scalar(
            text("""
            SELECT attname FROM pg_attribute
            WHERE attrelid=CAST(:table AS regclass) AND attnum>0 AND NOT attisdropped
            ORDER BY attnum LIMIT 1
        """),
            {"table": "public." + table},
        )
        statements = (
            f"INSERT INTO public.{table} SELECT * FROM public.{table} WHERE false",
            f'UPDATE public.{table} SET "{column}"="{column}" WHERE false',
            f"DELETE FROM public.{table} WHERE false",
            f"TRUNCATE public.{table} CASCADE",
        )
        for statement in statements:
            async with session.begin_nested() as savepoint:
                if allowed:
                    await session.execute(text(statement))
                else:
                    with pytest.raises(DBAPIError, match="fenced"):
                        await session.execute(text(statement))
                # Even successful truncation is rolled back inside the disposable DB.
                await savepoint.rollback()


async def test_writer_fence_defaults_modes_epochs_and_transaction_scope():
    engine = create_async_engine(safe_url())
    sessions = async_sessionmaker(engine)
    try:
        async with sessions() as session:
            assert (
                await session.execute(
                    text("SELECT owner, epoch FROM public.discovery_theme_writer WHERE id=1")
                )
            ).one() == ("legacy", 0)
            # The default denies discovery writes even in the dedicated test database.
            await _check_mutations(session, _LEGACY, allowed=True)
            await _check_mutations(session, _DISCOVERY, allowed=False)
            with pytest.raises(ValueError):
                await acquire_lease(
                    session, expected_epoch=1, discovery_mode="private", legacy_mode="observe"
                )
            assert (
                await session.scalar(text("SELECT public.switch_theme_writer(0, 'discovery')")) == 1
            )
            await _check_mutations(session, _TABLES, allowed=False)
            assert (
                await acquire_lease(
                    session, expected_epoch=1, discovery_mode="private", legacy_mode="off"
                )
                == 1
            )
            await _check_mutations(session, _DISCOVERY, allowed=True)
            await _check_mutations(session, _LEGACY, allowed=False)
            assert await session.scalar(text("SELECT public.switch_theme_writer(1, 'paused')")) == 2
            await _check_mutations(session, _TABLES, allowed=False)
            assert (
                await session.scalar(text("SELECT public.switch_theme_writer(2, 'discovery')")) == 3
            )
            async with session.begin_nested() as savepoint:
                with pytest.raises(DBAPIError, match="Stale"):
                    await acquire_lease(
                        session, expected_epoch=1, discovery_mode="shadow", legacy_mode="off"
                    )
                await savepoint.rollback()
            await _check_mutations(session, _TABLES, allowed=False)
            assert (
                await acquire_lease(
                    session, expected_epoch=3, discovery_mode="shadow", legacy_mode="off"
                )
                == 3
            )
            await _check_mutations(session, _DISCOVERY, allowed=True)
            await _check_mutations(session, _LEGACY, allowed=False)
            await session.rollback()
            assert not await session.scalar(
                text("SELECT current_setting('hello_stock.theme_writer_epoch', true)")
            )
            # Runtime roles receive no implicit operator or lease function grants.
            assert (
                await session.scalar(
                    text("""
                SELECT count(*) FROM pg_proc p, LATERAL aclexplode(p.proacl) a
                WHERE p.proname IN ('switch_theme_writer', 'acquire_discovery_theme_lease')
                  AND a.grantee=0 AND a.privilege_type='EXECUTE'
            """)
                )
                == 0
            )
    finally:
        await engine.dispose()


async def test_operator_cutover_waits_for_legacy_transaction_to_drain():
    engine = create_async_engine(safe_url())
    started = asyncio.Event()
    backend = None

    async def switch():
        nonlocal backend
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                backend = await connection.scalar(text("SELECT pg_backend_pid()"))
                started.set()
                return await connection.scalar(
                    text("SELECT public.switch_theme_writer(0, 'paused')")
                )
            finally:
                await transaction.rollback()

    task = None
    try:
        async with engine.connect() as holder:
            transaction = await holder.begin()
            await holder.execute(text("DELETE FROM public.themes WHERE false"))
            task = asyncio.create_task(switch())
            await asyncio.wait_for(started.wait(), 2)
            blocked = False
            for _ in range(100):
                blocked = await holder.scalar(
                    text("SELECT cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": backend}
                )
                if blocked:
                    break
                await asyncio.sleep(0.01)
            assert blocked and not task.done()
            await transaction.rollback()
            assert await asyncio.wait_for(task, 2) == 1
    finally:
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await engine.dispose()


async def test_capture_needs_only_lease_execution_on_the_owner_boundary():
    from uuid import uuid4

    role = "capture_" + uuid4().hex
    engine = create_async_engine(safe_url())
    try:
        async with engine.connect() as connection, connection.begin() as tx:
            await connection.execute(text(f"CREATE ROLE {role} NOLOGIN"))
            await connection.execute(
                text(f"GRANT EXECUTE ON FUNCTION public.lock_legacy_capture() TO {role}")
            )
            for epoch, target in enumerate(("legacy", "paused", "discovery")):
                if epoch:
                    await connection.execute(
                        text("SELECT public.switch_theme_writer(:epoch, :target)"),
                        {"epoch": epoch - 1, "target": target},
                    )
                await connection.execute(text(f"SET LOCAL ROLE {role}"))
                for privilege in ("SELECT", "UPDATE"):
                    assert not await connection.scalar(
                        text("SELECT has_table_privilege('public.discovery_theme_writer', :perm)"),
                        {"perm": privilege},
                    )
                allowed = await connection.scalar(text("SELECT public.lock_legacy_capture()"))
                assert allowed is (target == "legacy")
                await connection.execute(text("RESET ROLE"))
            await tx.rollback()
    finally:
        await engine.dispose()
