from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, delete, func, inspect, select, text
from sqlalchemy.engine import make_url
from test_alert_storage_postgres import URL, safe_url, sessions  # noqa: F401
from test_schema_integrity_postgres import _run

from news_agent.storage.models import (
    RuntimeAlert,
    RuntimeError,
    RuntimePollHour,
    RuntimeRun,
    RuntimeStep,
)
from news_agent.storage.repositories import RuntimeRunRepository

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
NOW = datetime(2026, 12, 25, 8, 30, tzinfo=UTC)


def test_poll_schema_round_trip_preserves_runtime_history():
    db = create_engine(make_url(safe_url()).set(drivername="postgresql+psycopg"))
    run_id = None
    try:
        with db.begin() as connection:
            run_id = connection.scalar(
                RuntimeRun.__table__.insert()
                .values(workflow="migration_test", status="completed", summary="Synthetic")
                .returning(RuntimeRun.id)
            )
        _run("-m", "alembic", "downgrade", "0011_schema_integrity")
        with db.connect() as connection:
            assert not inspect(connection).has_table("runtime_poll_hours")
            assert not any(
                i["name"] == "ix_runtime_runs_started_at_brin"
                for i in inspect(connection).get_indexes("runtime_runs")
            )
        _run("-m", "alembic", "upgrade", "head")
        _run("-m", "alembic", "check")
        with db.connect() as connection:
            assert connection.scalar(select(RuntimeRun.summary).where(RuntimeRun.id == run_id)) == (
                "Synthetic"
            )
            index = next(
                i
                for i in inspect(connection).get_indexes("runtime_runs")
                if i["name"] == "ix_runtime_runs_started_at_brin"
            )
            assert index["dialect_options"]["postgresql_using"] == "brin"
            assert inspect(connection).has_table("runtime_poll_hours")
    finally:
        _run("-m", "alembic", "upgrade", "head")
        if run_id is not None:
            with db.begin() as connection:
                connection.execute(delete(RuntimeRun).where(RuntimeRun.id == run_id))
        db.dispose()


def poll(**changes):
    return RuntimeRun(
        **{
            "workflow": "market_alert_assess",
            "trigger": "scheduler",
            "status": "completed",
            "summary": "{'evidence': 11}",
            "run_metadata": {},
            "started_at": NOW - timedelta(days=8, seconds=1),
            "completed_at": NOW - timedelta(days=8),
            **changes,
        }
    )


async def test_poll_retention_is_bounded_atomic_and_preserves_protected_rows(sessions):  # noqa: F811
    async with sessions() as session:
        valid = [
            poll(),
            poll(summary="{'evidence': 0}"),
            poll(workflow="market_alert_deliver", summary="0"),
            poll(started_at=NOW - timedelta(days=31), completed_at=NOW - timedelta(days=31)),
        ]
        protected = [
            poll(trigger="chat"),
            poll(workflow="daily_research_report"),
            poll(status="failed"),
            poll(summary="{'evidence': 1, 'actions': 1}"),
            poll(summary=None),
            poll(summary="{'evidence': 9999999999}"),
            poll(workflow="market_alert_deliver", summary="1"),
            poll(run_metadata={"detail": "keep"}),
            poll(chat_id=12),
            poll(telegram_user_id=12),
            poll(completed_at=None),
            poll(started_at=NOW),
            poll(completed_at=NOW - timedelta(days=7)),
            poll(),
            poll(),
            poll(),
        ]
        session.add_all(valid + protected)
        await session.flush()
        session.add_all(
            [
                RuntimeStep(
                    run_id=protected[-1].id,
                    workflow="poll",
                    step_name="read",
                    step_type="tool",
                    status="completed",
                ),
                RuntimeError(
                    run_id=protected[-2].id,
                    workflow="poll",
                    step_name="read",
                    error_message="Synthetic",
                ),
                RuntimeAlert(
                    run_id=protected[-3].id,
                    channel="telegram",
                    status="sent",
                    message_text="Synthetic",
                ),
                RuntimePollHour(
                    hour=NOW - timedelta(days=91),
                    workflow="market_alert_assess",
                    run_count=9,
                    evidence_count=99,
                ),
            ]
        )
        await session.flush()
        repo = RuntimeRunRepository(session)
        args = (NOW - timedelta(days=7), NOW - timedelta(days=90))
        original_ids = {row.id for row in valid + protected}
        async with session.begin_nested() as savepoint:
            assert await repo.compact_poll_counters(*args, limit=2) == 2
            await savepoint.rollback()
        assert set(await session.scalars(select(RuntimeRun.id))) >= original_ids
        assert await session.scalar(select(func.sum(RuntimePollHour.run_count))) == 9
        # The broad TTL cannot discard eligible counters before their rollup is saved.
        await repo.delete_started_before(NOW - timedelta(days=30))
        assert await session.get(RuntimeRun, valid[-1].id) is not None
        assert await repo.compact_poll_counters(*args, limit=2) == 2
        assert await repo.compact_poll_counters(*args, limit=2) == 2
        assert await repo.compact_poll_counters(*args, limit=2) == 0
        kept = set(await session.scalars(select(RuntimeRun.id)))
        assert {row.id for row in protected} <= kept
        assert not kept.intersection(row.id for row in valid)
        counts = (
            await session.execute(
                select(
                    func.sum(RuntimePollHour.run_count), func.sum(RuntimePollHour.evidence_count)
                )
            )
        ).one()
        assert counts == (4, 22)
        assert all(
            h.minute == h.second == h.microsecond == 0
            for h in await session.scalars(select(RuntimePollHour.hour))
        )


async def test_poll_retention_skips_locked_rows_and_overlapping_cleaners(sessions):  # noqa: F811
    async with sessions.begin() as session:
        row = poll()
        session.add(row)
        await session.flush()
        run_id = row.id
    try:
        async with sessions() as locker, sessions() as cleaner:
            await locker.scalar(
                select(RuntimeRun.id).where(RuntimeRun.id == run_id).with_for_update()
            )
            assert (
                await RuntimeRunRepository(cleaner).compact_poll_counters(
                    NOW - timedelta(days=7), NOW - timedelta(days=90)
                )
                == 0
            )
            await cleaner.rollback()
            await locker.rollback()
            await locker.execute(text("SELECT pg_advisory_xact_lock(1347374156)"))
            assert (
                await RuntimeRunRepository(cleaner).compact_poll_counters(
                    NOW - timedelta(days=7), NOW - timedelta(days=90)
                )
                == 0
            )
            await locker.rollback()
            assert (
                await RuntimeRunRepository(cleaner).compact_poll_counters(
                    NOW - timedelta(days=7), NOW - timedelta(days=90)
                )
                == 1
            )
            await cleaner.rollback()
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(RuntimeRun).where(RuntimeRun.id == run_id))
