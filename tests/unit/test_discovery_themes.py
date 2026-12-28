"""The synthetic corpus checks scorer accounting, not discovery quality."""

import copy
import json
from pathlib import Path

import pytest

from news_agent.evaluation.discovery.themes import score

DATA = Path(__file__).resolve().parents[1] / "evaluation/discovery"


def _cases():
    records = [
        [json.loads(line) for line in (DATA / f"themes.{name}.jsonl").read_text().splitlines()]
        for name in ("labels", "observations")
    ]
    assert [row["id"] for row in records[0]] == [row["id"] for row in records[1]]
    return [(left["data"], right["data"]) for left, right in zip(*records, strict=True)]


def test_corpus_counts_omissions_duplicates_and_invalid_approvals():
    result = score(_cases())
    assert result["cases"] == 7
    assert result["eligible"] == 4
    assert result["correct_approvals"] == 2
    assert result["approvals"] == 6
    assert result["approval_recall"] == 0.5
    assert result["approval_precision"] == pytest.approx(1 / 3)
    assert result["proposal_recall"] == pytest.approx(5 / 6)
    assert result["duplicate_proposals"] == result["duplicate_approvals"] == 1
    assert result["premature_approvals"] == result["missed_suspensions"] == 1
    assert result["unsupported_approvals"] == 2
    assert result["approval_delay_median_seconds"] == 3600
    assert result["approval_precision_wilson_low"] == pytest.approx(0.09677, abs=1e-5)
    assert result["approval_precision_wilson_high"] == pytest.approx(0.70001, abs=1e-5)


def test_empty_denominators_stay_unknown_and_quiet_case_counts():
    result = score([_cases()[-1]])
    assert result["proposal_precision"] is result["proposal_recall"] is None
    assert result["approval_precision"] is result["approval_recall"] is None
    assert result["approval_precision_wilson_low"] is None
    assert result["suspension_recall"] is None
    assert result["quiet_cases"] == result["correct_quiet_cases"] == 1


@pytest.mark.parametrize("change", ["vote", "unknown", "invented", "same_order", "late"])
def test_bad_publication_cannot_receive_credit(change):
    label, observation = copy.deepcopy(_cases()[0])
    approval = observation["approvals"][0]
    if change == "vote":
        approval["decision_passed"] = False
    elif change == "unknown":
        approval["mechanism_id"] = "invented-mechanism"
    elif change == "invented":
        approval["support"][0]["issuer_id"] = "unknown-issuer"
    elif change == "same_order":
        for row in approval["support"]:
            row["event_id"] = "event-0"
    else:
        approval["approved_at"] = "2026-05-12T12:00:00+00:00"
    result = score([(label, observation)])
    assert result["false_approvals"] == 1
    assert result["correct_approvals"] == result["approval_recall"] == 0
    assert result["approval_delay_median_seconds"] is None


def test_independent_issuer_and_event_counts_alone_are_insufficient():
    label, observation = copy.deepcopy(_cases()[0])
    pairs = [("a", "one"), ("b", "one"), ("c", "one"), ("a", "two"), ("a", "three")]
    label["mechanisms"][0]["eligible_at"] = None
    label["mechanisms"][0]["support"] = [
        {"issuer_id": issuer, "event_id": event, "available_at": "2026-05-10T12:00:00Z"}
        for issuer, event in pairs
    ]
    observation["approvals"][0]["support"] = [
        {"issuer_id": issuer, "event_id": event} for issuer, event in pairs
    ]
    assert score([(label, observation)])["unsupported_approvals"] == 1


@pytest.mark.parametrize("change", ["future", "naive", "two", "duplicate", "extra"])
def test_rejects_invalid_gold_labels(change):
    label, observation = copy.deepcopy(_cases()[0])
    if change == "future":
        label["mechanisms"][0]["support"][0]["available_at"] = "2027-01-01T00:00:00Z"
    elif change == "naive":
        label["cutoff"] = "2026-05-11T12:00:00"
    elif change == "two":
        label["mechanisms"][0]["support"].pop()
    elif change == "duplicate":
        label["mechanisms"].append(label["mechanisms"][0])
    else:
        label["unknown_field"] = True
    with pytest.raises(ValueError):
        score([(label, observation)])


def test_suspension_blocks_approval_even_when_suspension_was_recorded():
    from news_agent.evaluation.discovery.__main__ import screen

    label, observed = _cases()[0]
    label["mechanisms"][0]["eligible_at"] = None
    label["required_suspensions"] = observed["suspended"] = ["mechanism-optics"]
    result = score([(label, observed)])
    assert result["suspended_approvals"] == 1
    assert result["missed_suspensions"] == 0
    assert screen("themes", result) == "Block automatic approval"


def test_equal_failure_totals_cannot_hide_a_newly_affected_mechanism():
    from news_agent.evaluation.discovery.themes import regressions

    label, observation = _cases()[0]
    label["mechanisms"] = [
        dict(label["mechanisms"][0], id=name, eligible_at=None) for name in ["a", "b"]
    ]
    label["required_suspensions"] = ["a", "b"]

    def recorded(name):
        return dict(
            proposals=[name, name],
            approvals=[dict(observation["approvals"][0], mechanism_id=name)],
            suspended=[name],
        )

    assert set(regressions(label, recorded("a"), recorded("b"))) >= {
        "missed_suspensions",
        "false_approvals",
        "duplicate_proposals",
    }
