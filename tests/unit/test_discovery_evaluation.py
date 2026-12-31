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
