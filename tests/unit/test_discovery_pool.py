"""An observed mention can earn a link, never a confirmed issuer vote."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from news_agent.discovery.coverage import Policy
from news_agent.evaluation.discovery.pool import GAL_TERMS, pool_request
from news_agent.v2.pilot_sources import GAL
from news_agent.v2.pool import rank_leads, rank_leads_b2
from news_agent.v2.scoring import input_digest


def lead(key, title, ticker="AAA"):
    return {
        "id": str(key),
        "url": f"https://example.com/{key}",
        "observed_at": datetime(2026, 12, 29, tzinfo=UTC) + timedelta(minutes=key),
        "title": title,
        "tickers": [ticker],
        "eligible": False,
    }


def test_leads_prioritize_specific_changes_and_diversity_without_promoting_evidence():
    rows = [
        lead(1, "AAA secures $30 million contract"),
        lead(2, "AAA SECURES  $30 million contract"),
        lead(3, "AAA considers $5 billion acquisition"),
        lead(4, "BBB launches new processor", "BBB"),
        dict(lead(5, "AAA lands $30 million order"), url="https://example.com/2"),
    ]
    ordered = rank_leads(rows)
    assert [r["id"] for r in ordered] == ["5", "4", "1", "3"]
    assert rank_leads(rows[::-1], limit=2) == ordered[:2]
    assert ordered[-1]["tentative"] and ordered[-1]["quantified"]
    assert not any(r["eligible"] for r in rows + ordered)


def test_ambiguous_cancellation_and_reminiscence_do_not_count_as_business_corrections():
    rows = [
        lead(1, "AAA recalls 40,000 cars over safety concern"),
        lead(2, "I decided to cancel my AAA subscription"),
        lead(3, "AAA cancels its most popular shows"),
        lead(4, "AAA director recalls the past"),
        lead(5, "Why AAA stock is down today after a competitor reported $8B revenue"),
        lead(6, "AAA reports Q1 2022 earnings"),
        lead(7, "AAA cancels supply agreement"),
        lead(8, "BBB wins major contract and reports record earnings despite problems…"),
    ]
    assert {r["id"] for r in rank_leads(rows)} == {"1", "7"}


def test_b2_uses_prior_day_only_for_repeats_and_ignores_future_rows():
    start = lead(0, "")["observed_at"]
    rows = [
        lead(-1, "AAA secures $5 billion contract"),
        lead(1, "BBB secures $5 billion contract", "BBB"),
        lead(2, "AAA secures $5 billion contract"),
        lead(3, "CCC may secure $5 billion contract", "CCC"),
        lead(61, "DDD wins $10 billion contract", "DDD"),
    ]
    now = start + timedelta(hours=1)
    result = rank_leads_b2(rows, since=start, now=now)
    # Repeating a prior headline costs three points, a tentative action costs two.
    assert [r["id"] for r in result] == ["1", "3", "2"]
    assert result == rank_leads_b2(rows[::-1], since=start, now=now)
    assert rank_leads_b2(rows[1:], since=start, now=now)[0]["id"] == "2"
    assert not any("lead_score" in row for row in rows)
    assert all(not row["eligible"] for row in result)


def test_b2_rewards_distinct_reporting_without_counting_reprints_or_reversals():
    base = dict(lead(0, "AAA wins $10 million contract"), url="https://www.reuters.com/a")
    now = base["observed_at"]

    def points(other):
        rows = rank_leads_b2([base, other], since=now, now=now)
        return next(item["lead_score"] for item in rows if item["id"] == "0")

    story = dict(base, id="1", title="AAA wins $10 million supply contract", url="https://ft.com/a")
    comparison = points(dict(story, url="https://reuters.com/other"))
    assert points(story) == comparison + 1
    assert points(dict(story, title=base["title"] + " - Reuters")) == comparison
    assert points(dict(story, title="AAA denies it wins $10 million contract")) == comparison
    assert points(dict(story, title="AAA wins $11 million contract")) == comparison
    assert points(dict(story, url="https://ft.com.example.org/a")) == comparison


def test_b2_normalizes_official_hosts_and_requires_the_matching_ticker():
    official = dict(lead(1, "INTC announces product launch", "INTC"), url="https://www.intc.com/a")
    other = dict(lead(2, "AAA announces product launch", "AAA"), url="https://intc.com/b")
    rows = rank_leads_b2([official, other], since=official["observed_at"], now=other["observed_at"])
    assert [r["id"] for r in rows] == ["1", "2"]


def test_pool_model_packet_binds_exact_gal_title_scope_and_current_permission():
    row = rank_leads([lead(1, "AAA secures $30 million contract")])[0]
    row.update(feed=GAL, scope_id="scope", excerpt="hidden body")
    now = row["observed_at"]
    policy = Policy(
        source=GAL,
        publisher="GDELT",
        host="data.gdeltproject.org",
        path="/gdeltv3/gal/",
        rights_ref=GAL_TERMS,
        valid_from=now,
        expires=now + timedelta(hours=1),
        uses={"fetch", "store", "model", "quote"},
        quote_limit=220,
    )
    reviewed = {"1": input_digest({"scope": "scope", "title": row["title"]})}

    def candidate(item=row, permission=policy, at=now):
        req = pool_request(
            [item], cutoff=now, model="test", at=at, policy=permission, reviewed=reviewed
        )
        assert req.body["store"] is False
        payload = req.body["input"]
        assert "hidden body" not in payload and "example.com" not in payload
        return json.loads(payload)["candidates"][0]

    features = candidate()
    assert features.pop("headline") == row["title"]
    assert candidate(permission=None) == features
    assert candidate(at=policy.expires) == features
    for change in ({"enabled": False}, {"uses": {"store", "fetch", "quote"}}, {"quote_limit": 4}):
        assert candidate(permission=policy.model_copy(update=change)) == features
    for change in ({"feed": "other"}, {"scope_id": "other"}, {"title": "Rewritten title"}):
        assert candidate(dict(row, **change)) == features
    for change in (
        {"topics": ["hidden body"]},
        {"tickers": {"AAA": "hidden body"}},
        {"topics": {"capacity": "hidden body"}},
    ):
        with pytest.raises(ValueError):
            candidate(dict(row, **change), permission=None)
