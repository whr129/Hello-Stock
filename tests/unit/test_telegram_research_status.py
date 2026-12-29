from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.bot import research_status as status
from news_agent.settings import Settings


def test_candidate_references_require_the_saved_complete_format():
    assert status._references("Review required. Evidence observation IDs: 1, 2, 3") == {1, 2, 3}
    for definition in (
        "1, 2, 3",
        "Evidence observation IDs: 1, 2, 3",
        "Review required. Evidence observation IDs: 1, nope, 3",
    ):
        assert not status._references(definition)


@pytest.mark.parametrize("discovery", [False, True])
async def test_status_only_renders_safe_aggregate_fields(monkeypatch, discovery):
    stamp = datetime(2026, 12, 29, tzinfo=UTC)
    monkeypatch.setattr(
        status,
        "_discovery_state",
        AsyncMock(
            return_value={
                "sources": 15,
                "verified": 0,
                "used": Decimal("0.01"),
                "unsettled": 1,
                "leads": [],
                "sweep": SimpleNamespace(
                    started_at=stamp,
                    status="failed",
                    summary=(
                        "password=DO_NOT_SHOW {'observations': 913, "
                        "'exact_copies': 170, 'candidates': 0}"
                    ),
                ),
            }
        ),
    )
    monkeypatch.setattr(
        status,
        "health_report",
        AsyncMock(
            return_value={
                "collection_current": {"active_sources": 44, "current_errors": 2},
                "scheduler_current": {
                    "failed_workflows": 1,
                    "partial_workflows": 0,
                    "running_over_15_minutes": 0,
                },
                "fast_collection_24h": {"last_successful_poll": stamp},
                "feeds": {"issuer_release": {"fresh": 8, "approved": 9}},
                "internal": "DO_NOT_SHOW",
            }
        ),
    )
    result = await status.research_status(object(), Settings(_env_file=None), discovery=discovery)
    assert "DO_NOT_SHOW" not in result and "password" not in result
    assert "$0.0100" in result and "1 unsettled" in result and "failed" in result
    assert "notifications pending" in result
    if discovery:
        assert "913" in result and "170" in result
        assert "No recent candidates" in result
        status.health_report.assert_not_awaited()
    else:
        assert "Report ranking · B only" in result
        assert "8/9 fresh" in result and "2 current errors" in result
        assert "Verified issuers with current access · 0" in result
        status.health_report.assert_awaited_once()
