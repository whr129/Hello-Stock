"""Chat routing preserves skill boundaries and explicit historical cutoffs."""

from datetime import UTC, datetime, timedelta

import pytest

from news_agent.discovery.reports import ReportRequest, route_request

NOW = datetime(2026, 12, 29, 16, tzinfo=UTC)


def test_relative_days_and_last_week_use_local_calendar_and_dst():
    previous = route_request("What changed yesterday?", NOW)
    assert previous.end.isoformat() == "2026-12-28T23:59:59.999999-05:00"
    week = route_request("What changed last week?", NOW)
    assert week.skill == "weekly-review"
    assert week.start.isoformat() == "2026-12-21T00:00:00-05:00"
    assert week.end.isoformat() == "2026-12-27T23:59:59.999999-05:00"
    spring = route_request("/research yesterday", datetime(2026, 3, 9, 16, tzinfo=UTC))
    assert spring.end.astimezone(UTC) - spring.start.astimezone(UTC) == (
        timedelta(hours=23) - timedelta(microseconds=1)
    )


def test_verified_reply_precedes_routing_and_baseline_is_explicit():
    exact = ReportRequest(
        skill="research-followup",
        start=NOW - timedelta(days=1),
        end=NOW,
        references=("event@1.action",),
    )
    assert route_request("/research tomorrow", NOW, reply=exact) is exact
    baseline = NOW - timedelta(days=2)
    assert route_request("What changed since my last report?", NOW).baseline is None
    assert (
        route_request("What changed since my last report?", NOW, baseline=baseline).baseline
        == baseline
    )
    with pytest.raises(ValueError):
        route_request("/research", NOW, reply=exact.model_copy(update={"skill": "daily-research"}))
