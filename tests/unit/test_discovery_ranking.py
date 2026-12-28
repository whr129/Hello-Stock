"""Ranking metrics must retain omissions and distinguish model and fallback output."""

import json
from pathlib import Path

import pytest

from news_agent.evaluation.discovery.ranking import score


def case(**changes):
    labels = {
        "block_id": "week-1",
        "eligible": {"a": False, "b": True, "c": True},
        "expected_corrections": ["withdrawn"],
        "k": 2,
    }
    observed = {
        "shortlist": ["a", "b", "c"],
        "b": ["a", "b"],
        "c": ["b", "c"],
        "c_mode": "model",
        "b_corrections": ["withdrawn"],
        "c_corrections": ["withdrawn"],
    }
    observed.update(changes)
    return labels, observed


def test_paired_quality_preserves_retrieval_misses():
    label, observed = case()
    label["eligible"]["missed"] = True
    result = score([(label, observed)])
    assert result["shortlist_useful_recall_at_10"] == pytest.approx(2 / 3)
    assert result["b_useful_slot_efficiency"] == 0.5
    assert result["c_model_ndcg_at_2"] == 1
    assert result["paired_block_delta"] > 0
    assert result["paired_delta_ci95_low"] is None


@pytest.mark.parametrize("selected", [["b", "b"], ["outside"], ["a", "b", "c"]])
def test_invalid_selection_receives_no_credit(selected):
    result = score([case(c=selected)])
    assert result["c_invalid_cases"] == 1
    assert result["c_model_ndcg_at_2"] == 0
    assert result["c_useful_items"] == 0


def test_fallback_credit_belongs_only_to_deployed_mix():
    result = score([case(c=["a", "b"], c_mode="fallback")])
    assert result["c_ndcg_at_2"] == result["b_ndcg_at_2"]
    assert result["c_model_ndcg_at_2"] is None
    assert result["c_fallback_cases"] == 1
    assert result["paired_model_cases"] == 0
    assert score([case(c_mode="fallback")])["c_invalid_cases"] == 1
    assert score([case(c=["a", "b"], c_mode="fallback", c_corrections=[])])["c_invalid_cases"] == 1


def test_failure_and_valid_abstention_are_distinct():
    failed = score([case(c=[], c_mode="failure")])
    abstained = score([case(c=[])])
    assert failed["c_failure_cases"] == 1
    assert failed["c_abstentions"] == 0
    assert abstained["c_abstentions"] == 1
    assert abstained["c_correct_abstentions"] == 0
    assert abstained["c_useful_slot_efficiency"] == 0


def test_empty_census_has_no_ranking_denominator():
    label, observed = case(shortlist=[], b=[], c=[], b_corrections=[], c_corrections=[])
    label.update(eligible={}, expected_corrections=[])
    result = score([(label, observed)])
    assert result["b_ndcg_at_2"] is None
    assert result["shortlist_useful_recall_at_10"] is None
    assert result["c_correct_abstentions"] == 1
    assert result["c_correction_recall"] is None


def test_correction_outside_shortlist_and_invalid_baseline():
    result = score([case(b=["b", "c"], c_corrections=[])])
    assert result["b_invalid_cases"] == 1
    assert result["b_ndcg_at_2"] == 0
    assert result["b_correction_recall"] == 1
    assert result["c_correction_recall"] == 0
    assert result["paired_model_cases"] == 0


@pytest.mark.parametrize("shortlist", [["a", "a"], ["a", "unknown"]])
def test_invalid_shortlist_cannot_earn_quality_credit(shortlist):
    result = score([case(shortlist=shortlist)])
    assert result["invalid_shortlists"] == 1
    assert result["retrieved_useful_items"] == 0
    assert result["b_useful_items"] == result["c_useful_items"] == 0
    assert result["paired_model_cases"] == 0


def test_strict_labels_reject_unknown_fields_and_nonboolean_judgments():
    label, observed = case()
    label["eligible"]["a"] = "false"
    with pytest.raises(ValueError):
        score([(label, observed)])
    label, observed = case()
    observed["untrusted_metric"] = 1.0
    with pytest.raises(ValueError):
        score([(label, observed)])


def test_weekly_and_daily_are_separate():
    label, observed = case()
    label["k"] = 5
    observed["b"] = observed["shortlist"]
    result = score([(label, observed)])
    assert result["c_model_useful_share_at_5"] == 0.4
    with pytest.raises(ValueError, match="separately"):
        score([(label, observed), case()])


def test_uncertainty_counts_independent_blocks_and_is_seeded():
    repeated = [case() for _ in range(20)]
    assert score(repeated)["paired_blocks"] == 1
    assert score(repeated)["paired_delta_ci95_low"] is None
    for index, (label, _) in enumerate(repeated):
        label["block_id"] = f"block-{index // 2}"
    result = score(repeated)
    assert result["paired_blocks"] == 10
    assert result["paired_delta_ci95_low"] == result["paired_block_delta"]
    assert result == score(repeated)


def test_fixture_files_are_paired_and_valid():
    root = Path(__file__).parents[1] / "evaluation" / "discovery"
    labels = [json.loads(line) for line in (root / "ranking.labels.jsonl").read_text().splitlines()]
    observed = {
        row["id"]: row
        for line in (root / "ranking.observations.jsonl").read_text().splitlines()
        if (row := json.loads(line))
    }
    assert {row["id"] for row in labels} == observed.keys()
    for kind, k in (("daily", 2), ("weekly", 5)):
        rows = [
            (row["data"] | {"k": k}, observed[row["id"]]["data"])
            for row in labels
            if row["kind"] == kind
        ]
        assert all(observed[row["id"]]["kind"] == row["kind"] for row in labels)
        assert score(rows)["cases"] == len(rows)


def test_duplicate_correction_is_invalid_even_with_full_recall():
    duplicate = ["withdrawn", "withdrawn"]
    result = score([case(b_corrections=duplicate, c_corrections=duplicate)])
    assert result["c_correction_recall"] == 1
    assert result["b_invalid_cases"] == result["c_invalid_cases"] == 1
