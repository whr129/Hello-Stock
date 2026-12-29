"""Chat routing preserves skill boundaries and explicit historical cutoffs."""

from datetime import UTC, datetime, timedelta

import pytest

from news_agent.discovery.reports import ReportRequest, route_request

NOW = datetime(2026, 12, 29, 16, tzinfo=UTC)


@pytest.mark.parametrize(
    "text,skill,subject",
    [
        ("/research@HelloStockBot", "daily-research", None),
        ("What changed today?", "daily-research", None),
        ("/weekly", "weekly-review", None),
        ("What changed this week?", "weekly-review", None),
        ("/company NVDA", "company-research", "NVDA"),
        ("What happened with NVDA?", "company-research", "NVDA"),
        ("What happened to NVIDIA today?", "company-research", "NVIDIA"),
        ("Research company Applied Materials", "company-research", "Applied Materials"),
        ("/theme memory chips", "theme-research", "memory chips"),
        ("/themes@HelloStockBot", "theme-research", None),
        ("Research theme memory", "theme-research", "memory"),
        ("What changed since my last report?", "research-followup", None),
        ("/timeline MU", "company-research", "MU"),
        ("/signals NVDA", "company-research", "NVDA"),
    ],
)
def test_chat_intents(text, skill, subject):
    result = route_request(text, NOW)
    assert result.skill == skill
    assert result.subject == subject
    assert result.trigger == "requested"
    assert result.end == NOW


@pytest.mark.parametrize(
    "text",
    [
        "/memory",
        "/sourcehealth",
        "Hi",
        "Search the web for NVDA",
        "Should I buy NVDA?",
        "Research company NVDA online",
        "What is the weather on 2027-01-01?",
        "What happened to my memory?",
    ],
)
def test_unrelated_or_external_requests_stay_with_main_agent(text):
    assert route_request(text, NOW) is None


def test_dates_pin_the_whole_day_without_future_knowledge():
    result = route_request("/research on 2026-12-25", NOW)
    assert result.start.isoformat() == "2026-12-25T00:00:00-05:00"
    assert result.end.isoformat() == "2026-12-25T23:59:59.999999-05:00"
    assert result.as_of == result.end < NOW
    company = route_request("Research company MU as of 2026-12-25", NOW)
    assert company.end == result.end
    assert company.end.astimezone(UTC) - company.start == timedelta(days=30)
    today = route_request("/research 2026-12-29", NOW)
    assert today.end == NOW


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


@pytest.mark.parametrize(
    "text",
    [
        "/research 2027-01-01",
        "/company AMD NVDA",
        "/research 2026-02-30",
        "/research 2026-2-3",
        "Research theme memory last month",
        "Research theme memory past 5 days",
        "What changed this month?",
        "Research company MU since yesterday",
        "What happened with MU tomorrow?",
        "/research 12/25/2026",
        "/research from 2026-01-01 to 2026-02-01",
        "Research theme memory as of December 1",
    ],
)
def test_invalid_or_unsupported_dates_never_become_current_queries(text):
    with pytest.raises(ValueError):
        route_request(text, NOW)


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
