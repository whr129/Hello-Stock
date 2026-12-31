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


def test_suspension_blocks_approval_even_when_suspension_was_recorded():
    from news_agent.evaluation.discovery.__main__ import screen

    label, observed = _cases()[0]
    label["mechanisms"][0]["eligible_at"] = None
    label["required_suspensions"] = observed["suspended"] = ["mechanism-optics"]
    result = score([(label, observed)])
    assert result["suspended_approvals"] == 1
    assert result["missed_suspensions"] == 0
    assert screen("themes", result) == "Block automatic approval"
