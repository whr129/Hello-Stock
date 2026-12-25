"""Historical knowledge and session-aligned outcomes never affect replay inputs."""

from copy import deepcopy
from datetime import UTC, datetime

import pytest

from news_agent.v2.replay import blind_audit, outcome, replay
from news_agent.v2.shadow import compare_policies


def dataset():
    cutoff = "2026-01-01T22:00:00Z"
    event = {
        "event_key": "earnings",
        "revision": 1,
        "known_at": "2026-01-01T20:00:00Z",
        "published_at": "2026-01-01T19:00:00Z",
        "observed_at": "2026-01-01T20:00:00Z",
        "status": "active",
        "public": True,
        "review_eligible": True,
        "issuer_ids": ["stock"],
        "evidence": [{"title": "Synthetic results", "url": "https://example.com/results"}],
    }
    days = ["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]
    return {
        "cutoffs": [cutoff],
        "benchmark_issuer_id": "benchmark",
        "rosters": [
            {
                "known_at": "2025-12-31T00:00:00Z",
                "effective_at": "2025-12-31T00:00:00Z",
                "members": [{"issuer_id": "stock", "ticker": "STK", "industry": "Chips"}],
            }
        ],
        "events": [
            event,
            event
            | {
                "revision": 2,
                "known_at": "2026-01-03T00:00:00Z",
                "observed_at": "2026-01-03T00:00:00Z",
                "status": "retracted",
            },
        ],
        "assessments": [
            {
                "event_key": "earnings",
                "revision": 1,
                "assessed_at": "2026-01-01T21:00:00Z",
                "materiality": 2.5,
                "cost_usd": 0.01,
                "status": "completed",
            }
        ],
        "attention": [{"issuer_id": "stock", "known_at": "2026-01-01T20:00:00Z", "score": 50}],
        "labels": [
            {"event_key": "earnings", "useful": True, "critical": True, "industry": "Chips"}
        ],
        "sessions": [
            {"session": day, "open_at": day + "T14:30:00Z", "close_at": day + "T21:00:00Z"}
            for day in days
        ],
        "prices": [
            {
                "issuer_id": issuer,
                "session": day,
                "open": 100,
                "close": (110 + i * 2.5) if issuer == "stock" else (102 + i * 0.75),
                "adjustment_basis": "synthetic_split_adjusted",
            }
            for issuer in ("stock", "benchmark")
            for i, day in enumerate(days)
        ],
    }


def test_replay_uses_historical_revision_and_future_prices_only_for_outcomes():
    data = dataset()
    result = replay(data)
    day = result["days"][0]
    assert result["paired_cutoffs"] == data["cutoffs"]
    assert day["cost_usd"] == 0.01
    assert day["corrections"] == []
    assert day["later_revisions"][0]["revision"] == 2
    ranking = day["rankings"]["recorded_materiality"]
    assert ranking["critical_misses"] == []
    assert ranking["items"][0]["score"] == 2.5
    assert ranking["items"][0]["outcomes"]["1"]["relative_return"] == pytest.approx(0.08)
    assert ranking["items"][0]["outcomes"]["5"]["relative_return"] == pytest.approx(0.15)
    blind, key = blind_audit(result, seed=3)
    assert len(blind) == 3 and len(key) == 3
    assert all("score" not in row and "outcomes" not in row for row in blind)
    data["prices"][0]["close"] = 1
    data["labels"][0]["useful"] = False
    assert blind_audit(replay(data), seed=3)[0] == blind
    data["cutoffs"].append("2026-01-03T22:00:00Z")
    later = replay(data)["days"][1]
    assert later["corrections"][0]["status"] == "retracted"
    assert not later["rankings"]["recorded_materiality"]["items"]
    assert not later["comparable"]


def test_missing_history_prices_and_future_assessments_remain_explicit_gaps():
    data = dataset()
    data["assessments"][0]["assessed_at"] = "2026-02-01T00:00:00Z"
    result = replay(data)
    assert result["paired_cutoffs"] == []
    assert result["days"][0]["unscored_event_keys"] == ["earnings"]
    data["prices"] = []
    assert (
        outcome(data, "stock", datetime(2026, 1, 1, tzinfo=UTC), 1)["gap"]
        == "missing_issuer_or_benchmark_prices"
    )
    data["events"][0]["historical_partial"] = True
    assert "excluded_private_or_partial_history" in replay(data)["days"][0]["gaps"]
    data["events"][0]["observed_at"] = "2026-01-01T00:00:00"
    with pytest.raises(ValueError, match="timezone"):
        replay(data)
    data = dataset()
    data["prices"].append(deepcopy(data["prices"][0]))
    with pytest.raises(ValueError, match="Duplicate prices"):
        replay(data)


def test_shadow_rules_and_verified_feedback_stay_private_and_do_not_promote():
    base = {
        "revision": 1,
        "known_at": "2026-01-01T20:00:00Z",
        "decision_at": "2026-01-01T20:05:00Z",
        "assessed_at": "2026-01-01T20:04:00Z",
        "public": True,
        "review_eligible": True,
        "status": "active",
        "critical": True,
        "useful": True,
        "materiality": 2.4,
        "issuer_ids": ["stock"],
    }
    delivery = {
        "delivery_id": 1,
        "user_id": 10,
        "chat_id": 20,
        "confirmed": True,
        "sent_at": "2026-01-01T20:10:00Z",
    }
    feedback = {
        "delivery_id": 1,
        "user_id": 10,
        "chat_id": 20,
        "verified": True,
        "recorded_at": "2026-01-01T21:00:00Z",
        "label": "useful",
    }
    data = {
        "policies": {
            "current": {
                "materiality_threshold": 2.5,
                "cooldown_minutes": 30,
                "strict_sources": True,
            },
            "proposed": {
                "materiality_threshold": 2.0,
                "cooldown_minutes": 30,
                "strict_sources": True,
            },
        },
        "events": [
            base | {"event_key": "first", "thin_industry": True, "useful": False},
            base
            | {
                "event_key": "second",
                "outside_universe": True,
                "decision_at": "2026-01-01T20:15:00Z",
            },
        ],
        "deliveries": [delivery],
        "feedback": [feedback, feedback | {"chat_id": 30}],
        "pilot_deliveries": [delivery],
        "pilot_feedback": [],
    }
    result = compare_policies(data)
    assert not result["promotion_allowed"]
    assert result["policies"]["current"]["would_alert_count"] == 0
    assert result["policies"]["proposed"]["would_alert_count"] == 1
    assert result["policies"]["proposed"]["decisions"][1]["reason"] == "issuer_cooldown"
    assert result["policies"]["proposed"]["critical_outside_misses"] == ["second"]
    assert result["policies"]["proposed"]["thin_industry_irrelevant"] == ["first"]
    assert result["post_launch"]["responded"] == 1
    assert result["post_launch"]["rejected_feedback"] == 1
    assert result["pilot"]["useful_fraction_of_responses"] is None
    assert result["pilot"]["response_rate"] == 0


def test_withdrawn_revision_survives_replay():
    data = dataset()
    data["events"][1]["status"] = "withdrawn"
    data["cutoffs"].append("2026-01-03T01:00:00Z")
    last = replay(data)["days"][-1]
    assert last["corrections"] and not last["rankings"]["recorded_materiality"]["items"]


def test_critical_labels_apply_only_to_the_reviewed_day():
    data = dataset()
    data["labels"] = [{"event_key": "unrelated", "critical": True}]
    stats = replay(data)["paired_summary"]["strategies"]["recorded_materiality"]
    assert (stats["critical_labeled_days"], stats["critical_misses"]) == (0, None)


def test_later_assessment_is_visible_in_next_rolling_snapshot():
    data = dataset()
    data["cutoffs"] = ["2026-01-01T20:00:00Z", "2026-01-01T20:15:00Z"]
    data["assessments"][0]["assessed_at"] = "2026-01-01T20:01:00Z"
    first, second = replay(data)["days"]
    assert not first["rankings"]["recorded_materiality"]["items"]
    assert second["cost_usd"] == 0.01
    assert [i["score"] for i in second["rankings"]["recorded_materiality"]["items"]] == [2.5]


def test_partial_critical_review_preserves_known_misses_and_revision_scope():
    data = dataset()
    data["events"].append(data["events"][0] | {"event_key": "other", "issuer_ids": []})
    data["labels"] = [
        {"event_key": "other", "critical": True},
        {"event_key": "earnings", "revision": 2, "critical": False},
        {"event_key": "earnings", "cutoff": "2026-01-02T22:00:00Z", "critical": False},
    ]
    day = replay(data)["days"][0]
    assert day["critical_coverage"] == {"reviewed": 1, "expected": 2}
    ranking = day["rankings"]["recorded_materiality"]
    assert ranking["critical_misses"] is None
    assert ranking["observed_critical_misses"] == ["other"]
    data["labels"].append({"event_key": "earnings", "critical": False})
    assert replay(data)["days"][0]["rankings"]["recorded_materiality"]["critical_misses"] == [
        "other"
    ]
    data["labels"].append({"event_key": "earnings", "revision": 1, "critical": True})
    with pytest.raises(ValueError, match="Duplicate labels"):
        replay(data)


def competition():
    data = dataset()
    event, assessment = data["events"][0], data["assessments"][0]
    members, events, assessments, attention, labels = [], [], [], [], []
    for i in range(6):
        issuer, key = f"i{i}", f"e{i}"
        members.append({"issuer_id": issuer, "industry": "Chips"})
        events.append(event | {"event_key": key, "issuer_ids": [issuer], "event_id": i + 1})
        assessments.append(assessment | {"event_key": key, "materiality": i / 2})
        attention.append(data["attention"][0] | {"issuer_id": issuer, "score": 6 - i})
        labels.append({"event_key": key, "useful": i == 5, "critical": i == 5})
    data["rosters"][0]["members"] = members
    data.update(events=events, assessments=assessments, attention=attention, labels=labels)
    return data


def test_display_depth_and_rank_sensitivity_resolve_reversed_six_name_rankings():
    data = competition()
    pool = []
    result = replay(data, review_pool=pool)
    assert len(pool) == 6
    assert all(
        set(r) == {"event_key", "revision", "cutoff", "issuer_ids", "evidence"} for r in pool
    )
    row = result["days"][0]["rankings"]
    for name, hit in (("attention", 0), ("recorded_materiality", 1)):
        ranking = row[name]
        assert len(ranking["items"]) == 2
        assert ranking["precision_at_1"] == hit
        assert ranking["precision_at_2"] == hit / 2
        assert ranking["ndcg_at_2"] == hit
        assert ranking["critical_misses"] == ([] if hit else ["e5"])
    data["assessments"][4]["materiality"] = 3
    second = replay(data)["days"][0]["rankings"]["recorded_materiality"]
    assert second["ndcg_at_2"] == pytest.approx(0.63093)
    assert second["precision_at_2"] == 0.5
    assert second["precision_at_1"] == 0


def test_unshown_events_do_not_earn_credit_and_shared_events_count_once():
    data = competition()
    data["events"][-1]["issuer_ids"] = ["i4"]
    data["assessments"][4]["materiality"] = 3
    ranking = replay(data)["days"][0]["rankings"]["recorded_materiality"]
    assert ranking["critical_misses"] == ["e5"]
    assert ranking["useful_items"] == 0
    assert ranking["items"][0]["event_keys"] == ["e4"]
    data["events"][-1]["issuer_ids"] = ["i4", "i5"]
    data["assessments"][4]["materiality"] = 1
    ranking = replay(data)["days"][0]["rankings"]["recorded_materiality"]
    assert ranking["duplicate_event_fraction"] == 0.5
    assert ranking["useful_items"] == 1
    assert ranking["ndcg_at_2"] == 1


def test_free_audit_exposes_missing_cutoffs_and_paid_abstentions():
    data = competition()
    data.update(attention=[], assessments=[])
    schedule = data["cutoffs"] + ["2026-01-02T22:00:00Z"]
    paid = replay(data, schedule=schedule)
    assert not paid["paired_cutoffs"]
    summary = paid["all_cutoffs"]
    assert summary["missing_snapshots"] == 1
    recorded = summary["strategies"]["recorded_materiality"]
    assert recorded["observed_critical_misses"] == 1
    assert recorded["critical_misses"] is None
    free = replay(data, schedule=schedule, strategies=("evidence", "distinct_events"))
    assert free["paired_cutoffs"] == data["cutoffs"]
    assert free["all_cutoffs"]["observed_cost_usd"] == 0
    rows, mapping = blind_audit(free)
    assert len(rows) == 4 and len(mapping) == 2
    assert all("score" not in row and "revision" in row for row in rows)
    assert not free["days"][1]["rankings"]["evidence"]["items"]


def test_probability_challenger_and_unknown_labels_do_not_fabricate_metrics():
    data = dataset()
    data["labels"] = []
    data["assessments"][0]["probabilities"] = [0, 0, 0.5, 0.5]
    ranking = replay(data, strategies=("upper_probability",))["days"][0]["rankings"]
    item = ranking["upper_probability"]
    assert item["items"][0]["score"] == 1
    assert item["ndcg_at_2"] is item["precision_at_2"] is item["useful_fraction"] is None
    data["assessments"][0]["probabilities"] = [1, 0, 0, 1]
    with pytest.raises(ValueError, match="probabilities"):
        replay(data)
