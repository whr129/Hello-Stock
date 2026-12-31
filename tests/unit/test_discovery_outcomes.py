"""Synthetic outcome, point-in-time review, and negative controls."""

import json
from datetime import datetime

import pytest

from news_agent.evaluation.discovery.monitoring import (
    main,
)
from news_agent.evaluation.discovery.outcomes import (
    Disclosure,
    FrozenApproval,
    evaluate,
    scorecard,
)

CUTOFF = datetime.fromisoformat("2026-01-05T23:00:00Z")


def _approval(**changes):
    return FrozenApproval.model_validate(
        dict(
            mechanism="one",
            policy="B",
            cohort="synthetic",
            direction="up",
            approved_at="2025-10-01T13:30:00Z",
            members=("A", "B"),
            sector="S",
            benchmark="M",
            benchmark_version="v1",
            milestone="shipment",
            invalidator="withdrawal",
            evidence_refs=("original",),
        )
        | changes
    )


def _market():
    sessions = [
        dict(session=d, open_at=d + "T13:30:00Z", close_at=d + "T20:00:00Z")
        for d in ("2025-10-01", "2025-10-02", "2025-10-31", "2025-12-30")
    ]
    prices = [
        dict(
            issuer_id=k,
            session=d["session"],
            open=100,
            close=v,
            adjustment_basis="adjusted_open_and_close",
        )
        for d in sessions
        for k, v in {"A": 110, "B": 90, "S": 100, "M": 100}.items()
    ]
    return dict(benchmark_issuer_id="M", sessions=sessions, prices=prices)


def _review(**changes):
    return Disclosure.model_validate(
        dict(
            mechanism="one",
            published_at="2025-10-29T12:00:00Z",
            observed_at="2025-10-31T20:00:01Z",
            ref="review",
            verdict="contradicted",
            permitted=True,
        )
        | changes
    )


def test_signal_and_exits_are_frozen_across_later_disclosure():
    signal = _approval()
    with pytest.raises(ValueError):
        signal.policy = "C"
    first = evaluate(
        [signal], [_review()], _market(), CUTOFF, first_briefs={"one": "2025-10-04T12:00Z"}
    )
    assert first[0]["entry"] == "2025-10-02"
    assert first[0]["exit"] == "2025-10-31"
    assert first[0]["first_brief_at"] == "2025-10-04T12:00Z"
    assert [r["business"] for r in first] == ["unresolved", "contradicted", "pending"]
    assert [r["business_refs"] for r in first] == [[], ["review"], []]
    assert all(r["issuers"] == ("A", "B") for r in first)
    # Float arithmetic once turned +10% and -10% into a small positive.
    assert first[0]["basket"] == 0 and first[0]["signed_sector_excess"] == 0
    assert not first[0]["direction_hit"] and not scorecard(first)[0]["sector_hits"]
    with pytest.raises(ValueError, match="one signal"):
        evaluate([signal, signal], [], _market(), CUTOFF)


def test_synthetic_cli_preserves_aggregate_boundary(capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["monitoring", "--synthetic"])
    main()
    data = json.loads(capsys.readouterr().out)
    assert data["cohort"] == "synthetic" and data["signals"] == 6
    assert "2025-12" in data["monthly_preview"] and "grouping" in data["weekly_preview"]
    assert "approval_refs" not in str(data) and "business_refs" not in str(data)
