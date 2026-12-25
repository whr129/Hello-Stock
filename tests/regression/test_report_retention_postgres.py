from datetime import UTC, datetime, timedelta

import pytest
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.storage.repositories import RuntimeRunRepository


@pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
async def test_log_cleanup_preserves_unresolved_daily_deliveries(sessions):  # noqa: F811
    now = datetime.now(UTC)
    async with sessions() as session:
        repo = RuntimeRunRepository(session)
        runs = {}
        for workflow, status, age in [
            ("daily_research_report", "unknown", 31),
            ("daily_research_report", "sending", 31),
            ("daily_research_report", "delivered", 31),
            ("daily_research_report", "failed", 1),
            ("legacy_log", None, 31),
        ]:
            run = await repo.start(
                workflow=workflow, trigger="test", metadata={"delivery_status": status}
            )
            run.started_at = now - timedelta(days=age)
            runs[status] = run.id
        await session.flush()
        await repo.delete_started_before(now - timedelta(days=30))
        session.expire_all()
        for status, run_id in runs.items():
            assert (await repo.get(run_id) is not None) == (
                status in {"unknown", "sending", "failed"}
            )
