"""The offline evaluator must detect bad recordings without rewarding partial runs."""

import json
from pathlib import Path
from shutil import copytree

import pytest

from news_agent.evaluation.discovery import traces
from news_agent.evaluation.discovery.__main__ import evaluate, markdown, read_rows

PACK = Path(__file__).resolve().parents[1] / "evaluation" / "discovery"


def test_synthetic_scorer_controls_and_catalog_coverage():
    report = evaluate(PACK)
    assert "Synthetic controls" in markdown(report)
    assert not report["not_evaluated"]
    sections = report["sections"]
    mcp = sections["MCP tools"]
    assert mcp["metrics"]["tools_covered"] == len(traces.TOOLS) == 7
    assert mcp["failures"] == {"read-pin-drift": ["pin_or_denial", "tool_path"]}
    agent = sections["Agent skills"]
    assert agent["metrics"]["skills_covered"] == len(traces.SKILLS) == 5
    assert agent["failures"] == {
        "agent-unsupported": ["unsupported_claim"],
        "agent-missed-correction": ["corrections"],
    }
    assert agent["metrics"]["judge_false_accepts"] == 1
    assert sections["Daily ranking"]["metrics"]["cases"] == 4
    assert sections["Weekly ranking"]["metrics"]["cases"] == 2
    assert sections["Daily ranking"]["metrics"]["c_invalid_cases"] == 1
    assert sections["Weekly ranking"]["metrics"]["c_failure_cases"] == 1
    assert sections["Theme discovery"]["metrics"]["missed_suspensions"] == 1


@pytest.mark.parametrize("damage", ["missing", "duplicate", "wrong_kind", "changed_labels"])
def test_refuse_mismatched_inputs(tmp_path, damage):
    folder = copytree(PACK, tmp_path / "pack")
    path = folder / "traces.observations.jsonl"
    rows = path.read_text().splitlines()
    if damage == "missing":
        rows.pop()
    elif damage == "duplicate":
        rows.append(rows[0])
    elif damage == "wrong_kind":
        rows[0] = json.dumps(json.loads(rows[0]) | {"kind": "weekly"})
    else:
        (folder / "traces.labels.jsonl").unlink()
    path.write_text("\n".join(rows) + "\n")
    with pytest.raises(ValueError):
        evaluate(folder)


def test_reordered_observations_join_by_identity(tmp_path):
    folder = copytree(PACK, tmp_path / "pack")
    data = folder / "traces.observations.jsonl"
    data.write_text("\n".join(reversed(data.read_text().splitlines())))
    assert evaluate(folder)["sections"] == evaluate(PACK)["sections"]


def test_forbidden_fallback_and_missing_metrics():
    key = "agent-revoked"
    label = read_rows(PACK, "labels")[0][key].data
    output = read_rows(PACK, "observations")[0][key].data
    output["calls"] *= 2
    output.update(cost_usd=None, violations=["denial_bypass"])
    report = traces.score([(key, (label, output))], agent=True)
    assert report["metrics"]["critical_failures"] == 1
    assert report["metrics"]["total_cost_usd"] is None
    assert report["metrics"]["judge_pass_rate"] is None
    assert set(report["failures"][key]) == {"pin_or_denial", "policy", "tool_path"}


def test_omitted_claim_and_wrong_citation_are_distinct():
    key = "agent-company"
    label = read_rows(PACK, "labels")[0][key].data
    output = read_rows(PACK, "observations")[0][key].data
    output["claims"] = {"order-volume": ["E1@1.trial"]}
    report = traces.score([(key, (label, output))], agent=True)
    assert report["metrics"]["claim_precision"] == 0
    assert report["metrics"]["claim_recall"] == 0
    assert report["failures"][key] == ["omission", "unsupported_claim"]


def test_candidate_policy_needs_both_sample_size_and_positive_lower_bound():
    from news_agent.evaluation.discovery.__main__ import screen

    daily = evaluate(PACK)["sections"]["Daily ranking"]["metrics"]
    assert screen("daily", daily).startswith("Investigate")
    daily.update(c_invalid_cases=0, paired_model_cases=20, paired_block_delta=0.10)
    assert screen("daily", daily).startswith("Inconclusive")
    daily.update(c_useful_items=daily["b_useful_items"], paired_delta_ci95_low=0)
    assert screen("daily", daily) == "Retain B"
    daily.update(paired_delta_ci95_low=0.01)
    assert screen("daily", daily) == "Independent review required"


def test_approval_recall_cannot_hide_a_missed_suspension():
    from news_agent.evaluation.discovery.__main__ import screen

    metrics = evaluate(PACK)["sections"]["Theme discovery"]["metrics"]
    metrics.update(
        premature_approvals=0,
        unsupported_approvals=0,
        duplicate_approvals=0,
        failed_vote_approvals=0,
        suspended_approvals=0,
        unproposed_approvals=0,
        approval_recall=1.0,
        approval_precision=1.0,
    )
    assert screen("themes", metrics) == "Block automatic approval"
    metrics.update(missed_suspensions=0)
    assert screen("themes", metrics) == "Inconclusive sample"


def test_routing_failure_cannot_demonstrate_a_skill():
    key = "agent-theme"
    label = read_rows(PACK, "labels")[0][key].data
    output = read_rows(PACK, "observations")[0][key].data
    output["skill"] = None
    report = traces.score([(key, (label, output))], agent=True)
    assert report["metrics"]["skills_covered"] == 0
    assert report["failures"][key] == ["routing"]


def test_regression_replay_catches_new_omissions_and_rejects_mixed_splits(tmp_path):
    folder = copytree(PACK, tmp_path / "new")
    assert evaluate(folder, PACK)["sections"]["Theme discovery"]["failures"] == {}
    output = folder / "themes.observations.jsonl"
    rows = [json.loads(line) for line in output.read_text().splitlines()]
    rows[0]["data"].update(proposals=[], approvals=[])
    output.write_text("\n".join(map(json.dumps, rows)))
    result = evaluate(folder, PACK)["sections"]["Theme discovery"]
    assert result["failures"]["theme-valid"] == ["lost_valid_approval", "lost_valid_proposal"]
    assert result["metrics"]["regressed_cases"] == 1
    meta = folder / "manifest.json"
    meta.write_text(meta.read_text().replace('"synthetic"', '"holdout"'))
    with pytest.raises(ValueError, match="identical"):
        evaluate(folder, PACK)
