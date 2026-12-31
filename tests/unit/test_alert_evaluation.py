from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.alerts.decision import JevDecision, JevError, JevUsage
from news_agent.evaluation.alerts import (
    evaluate_cases,
    load_cases,
    reservation_usd,
    summarize,
)


def decision(delivery="immediate_alert", confidence=0.95, label="negative", cost=0.00001):
    return JevDecision(
        delivery=delivery,
        confidence=confidence,
        materiality=2.0,
        event_type="guidance",
        reason_code="material_new_event",
        sentiments={"ALDRX": label},
        model="typesafe/jev-1.14",
        usage=JevUsage(input_tokens=100, output_tokens=0, cost=cost),
        probabilities={},
        attempts=1,
    )


def row(expected, actual, *, expected_label="negative", actual_label="negative"):
    return {
        "expected_delivery": expected,
        "expected_sentiments": {"ALDRX": expected_label},
        "decision": decision(actual, label=actual_label).model_dump(mode="json"),
        "host_guard": {"allowed": actual == "immediate_alert"},
        "reported_cost_usd": 0.00001,
        "budget_consumed_usd": 0.00001,
        "input_tokens": 100,
    }


def test_metrics_measure_false_urgent_and_per_label_errors():
    rows = [
        row("immediate_alert", "immediate_alert"),
        row("daily_report", "immediate_alert", expected_label="neutral", actual_label="negative"),
        row("ignore", "ignore", expected_label="unknown", actual_label="unknown"),
    ]
    metrics = summarize(rows, expected_cases=3)
    assert metrics["urgent_precision"] == 0.5
    assert metrics["urgent_recall"] == 1
    assert metrics["route_accuracy"] == pytest.approx(2 / 3)
    assert metrics["sentiment_by_label"]["negative"]["precision"] == 0.5
    assert metrics["sentiment_by_label"]["neutral"]["recall"] == 0
    assert not metrics["quality_gate_passed"]


def test_zero_predicted_alerts_cannot_pass_quality_gate():
    metrics = summarize([row("ignore", "ignore")], expected_cases=1)
    assert metrics["route_accuracy"] == 1
    assert metrics["urgent_precision"] is None
    assert not metrics["quality_gate_passed"]


def test_low_confidence_urgent_predictions_cannot_pass_gate():
    item = row("immediate_alert", "immediate_alert")
    item["decision"]["confidence"] = 0.5
    metrics = summarize([item], expected_cases=1)
    assert metrics["urgent_precision"] == 1
    assert metrics["confidence_coverage"] == 0
    assert not metrics["quality_gate_passed"]


async def test_budget_reserved_before_each_call_and_missing_cost_charged_conservatively():
    cases = load_cases(max_cases=2)
    client = SimpleNamespace(assess=AsyncMock(return_value=decision(cost=None)))
    reserve = reservation_usd(cases[0])
    assert reservation_usd(cases[0], provider="openai") > reserve
    rows, summary = await evaluate_cases(cases, client, max_cost_usd=reserve)
    assert client.assess.await_count == 1
    assert rows[0]["budget_consumed_usd"] == reserve
    assert summary["cost_missing_count"] == 1
    assert summary["stop_reason"] == "budget_guard"
    assert not summary["quality_gate_passed"]


def test_openai_cli_prefers_environment_over_dotenv(monkeypatch, tmp_path, capsys):
    import sys

    from news_agent.evaluation import alerts

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("OPENAI_API_KEY=dotenv-key\n")
    monkeypatch.setenv("OPENAI_API_KEY", "environment-key")
    monkeypatch.setattr(sys, "argv", ["alerts", "--live", "--provider", "openai"])
    captured = {}

    class Client:
        def __init__(self, config):
            captured["key"] = (
                config if isinstance(config, str) else config.api_key.get_secret_value()
            )

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

    from news_agent.alerts import openai_decision

    monkeypatch.setattr(openai_decision, "OpenAIDecisionClient", Client)
    evaluate = AsyncMock(return_value=([], {"quality_gate_passed": True}))
    monkeypatch.setattr(alerts, "evaluate_cases", evaluate)
    monkeypatch.setattr(alerts, "write_reports", lambda *_: (tmp_path / "rows", tmp_path / "sum"))
    alerts.main()
    assert captured["key"] == "environment-key"
    assert evaluate.call_args.kwargs["provider"] == "openai"
    output = capsys.readouterr().out
    assert "environment-key" not in output and "dotenv-key" not in output


async def test_openai_failure_keeps_estimated_usage_and_stops_on_credit_error():
    client = SimpleNamespace(
        assess=AsyncMock(
            side_effect=JevError(
                "billing",
                status_code=402,
                usage=JevUsage(input_tokens=100, output_tokens=0, cost=0.00001),
            )
        )
    )
    rows, summary = await evaluate_cases(
        load_cases(max_cases=2), client, max_cost_usd=0.1, provider="openai"
    )
    assert client.assess.await_count == 1
    assert rows[0]["reported_cost_usd"] is None
    assert rows[0]["estimated_cost_usd"] == 0.00001
    assert summary["budget_consumed_usd"] == 0.00001
    assert summary["stop_reason"] == "provider_auth_or_credit"
    assert not summary["quality_gate_passed"]


def test_alert_holdouts_are_balanced_and_disjoint_from_each_other_and_calibration():
    from news_agent.evaluation.alerts import ROOT

    corpus = ROOT / "tests/evaluation"
    calibration = load_cases()
    baseline = load_cases(corpus / "market_alert_holdout_cases.jsonl")
    holdout = load_cases(corpus / "market_alert_openai_holdout_cases.jsonl")
    locked = calibration + baseline
    expected = {"immediate_alert": 8, "daily_report": 8, "ignore": 8}
    assert Counter(case.expected_delivery for case in baseline) == expected
    assert Counter(case.expected_delivery for case in holdout) == expected
    assert len({case.id for case in locked + holdout}) == len(locked) + len(holdout)
    assert not (
        {case.state["evidence"][0]["text"] for case in holdout}
        & {case.state["evidence"][0]["text"] for case in locked}
    )
    assert {"correction", "source_ambiguity", "prompt_injection"} <= {
        case.category for case in holdout
    }
    assert all(case.synthetic and case.rationale for case in baseline + holdout)
