from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.bot.research_replies import WORKFLOW, remember_report, resolve_reply
from news_agent.discovery.reports import Report, ReportRequest
from news_agent.storage.models import RuntimeRun

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_confirmed_report_references_are_durable_and_owner_scoped(sessions):  # noqa: F811
    owner = uuid4().int % 1_000_000_000 + 1
    now = datetime.now(UTC)
    request = ReportRequest(skill="daily-research", start=now - timedelta(hours=1), end=now)
    report = Report(
        status="complete",
        text="Private report text must not be copied",
        skill_digest="fixture",
        calls=[],
        items=[{"id": "item", "refs": ["event@1.action"]}],
    )
    await remember_report(sessions, owner, 8, request, report)
    await remember_report(sessions, owner, 8, request, report)
    async with sessions() as session:
        rows = (
            await session.scalars(
                select(RuntimeRun).where(
                    RuntimeRun.workflow == WORKFLOW,
                    RuntimeRun.chat_id == owner,
                )
            )
        ).all()
        assert len(rows) == 1 and rows[0].summary is None
        assert "Private report" not in str(rows[0].run_metadata)
        assert (
            await session.scalar(
                select(func.count())
                .select_from(RuntimeRun)
                .where(
                    RuntimeRun.workflow == "daily_research_report",
                    RuntimeRun.chat_id == owner,
                )
            )
            == 0
        )
    result = await resolve_reply(sessions, owner, 8, "evidence", now + timedelta(seconds=1))
    assert result.references == ("event@1.action",)
    assert await resolve_reply(sessions, owner + 1, 8, "evidence", now) is None
    report.items[0]["refs"] = ["different@2.action"]
    with pytest.raises(ValueError, match="cannot change"):
        await remember_report(sessions, owner, 8, request, report)
