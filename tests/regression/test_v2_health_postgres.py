import json
from datetime import UTC, datetime

import pytest
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.settings import Settings
from news_agent.storage.models import RuntimeRun
from news_agent.v2.health import health_report

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_operator_health_is_read_only_and_redacts_runtime_details(
    sessions, monkeypatch,  # noqa: F811
):
    monkeypatch.setattr("news_agent.v2.health.approved_source", lambda _: None)
    now = datetime.now(UTC)
    async with sessions.begin() as session:
        session.add(
            RuntimeRun(
                workflow="research_projection",
                trigger="scheduler",
                status="failed",
                started_at=now,
                summary="PRIVATE_TRANSCRIPT_SENTINEL",
                chat_id=1234567,
                telegram_user_id=1234567,
            )
        )
    settings = Settings(_env_file=None, DATABASE_URL=URL, DAILY_RESEARCH_REPORT_ENABLED=False)
    first = await health_report(sessions, settings, now=now)
    second = await health_report(sessions, settings, now=now)
    assert first == second
    assert first["scheduler_24h"]["failed"] >= 1
    assert first["flags"]["daily_research_report_enabled"] is False
    assert first["flags"]["market_alert_strict_sources"] is True
    assert first["flags"]["market_price_pipeline_interval_seconds"] == 0
    assert first["quality_evaluation"] == "not_checked"
    assert "company_feed_unavailable" in first["gaps"]
    serialized = json.dumps(first, default=str)
    assert "PRIVATE_TRANSCRIPT_SENTINEL" not in serialized
    assert "1234567" not in serialized
    assert "database_url" not in serialized
