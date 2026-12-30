"""An observed mention can earn a link, never a confirmed issuer vote."""

from datetime import UTC, datetime, timedelta

from news_agent.v2.pool import rank_leads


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
