"""Synthetic outcome, point-in-time review, and negative controls."""

import json
from datetime import date, datetime, timedelta

import pytest

from news_agent.evaluation.discovery.market import measure
from news_agent.evaluation.discovery.monitoring import (
    WeekAudit,
    main,
    monthly_text,
    synthetic_rows,
    weekly_text,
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


@pytest.mark.parametrize(
    "changes",
    [
        {"policy": "C"},
        {"cohort": "historical"},
        {"benchmark": "other"},
        {"benchmark_version": "other"},
    ],
)
def test_no_mixed_versions(changes):
    with pytest.raises(ValueError, match="Separate"):
        evaluate([_approval(), _approval(mechanism="other", **changes)], [], _market(), CUTOFF)


def test_restricted_disclosures_and_competing_evidence():
    prior = _review(verdict="confirmed", observed_at="2025-10-30T12:00Z", ref="prior")
    withdrawn = _review(permitted=False, ref="hidden")
    rows = evaluate([_approval()], [withdrawn, prior], _market(), CUTOFF)
    assert rows[0]["business"] == "confirmed"
    assert rows[1]["business"] == "unresolved" and rows[1]["business_refs"] == []
    assert "hidden" not in str(rows)
    opposing = _review(verdict="confirmed", ref="opposition")
    rows = evaluate([_approval()], [opposing, _review()], _market(), CUTOFF)
    assert rows[1]["business"] == "unresolved"
    assert rows[1]["business_refs"] == ["opposition", "review"]
    with pytest.raises(ValueError, match="later disclosure"):
        evaluate([_approval()], [_review(published_at="2025-09-30T15:00Z")], _market(), CUTOFF)


def test_late_quote_cannot_fill_a_previous_gap_or_rewrite_the_original_receipt():
    panel = _market()
    panel["prices"][-4]["known_at"] = "2026-01-06T11:00Z"
    earlier = evaluate([_approval()], [_review()], panel, CUTOFF)
    assert earlier[1]["status"] == "price_gap" and earlier[1]["business"] == "contradicted"
    assert "gaps 1" in monthly_text(earlier, "2025-12")
    later = evaluate([_approval()], [_review()], panel, CUTOFF + timedelta(days=1))
    assert later[1]["status"] == "measured"
    assert "amendment" in monthly_text(later, "2025-12", amendment=True)
    assert "gaps 1" in monthly_text(earlier, "2025-12")


def test_calendar_and_adjusted_quotes_are_checked_before_scoring():
    panel = _market()
    sessions = [s["session"] for s in panel["sessions"]]
    with pytest.raises(ValueError, match="inventory"):
        evaluate([_approval()], [], panel, CUTOFF, expected_sessions=sessions[:-1])
    panel["sessions"] = []
    assert all(
        r["status"] == "calendar_gap" for r in measure([_approval().signal()], panel, CUTOFF)
    )
    panel = _market()
    panel["prices"][1]["adjustment_basis"] = "unadjusted"
    with pytest.raises(ValueError, match="adjusted"):
        evaluate([_approval()], [], panel, CUTOFF)
    panel = _market()
    panel["prices"].append(panel["prices"][0])
    with pytest.raises(ValueError, match="adjusted"):
        evaluate([_approval()], [], panel, CUTOFF)


def test_synthetic_holdout_counts_keep_downside_losses_and_delisting():
    rows = synthetic_rows()
    summary = scorecard(rows)
    assert len(rows) == 18
    assert [(r["measured"], r["pending"], r["unscored"], r["gaps"]) for r in summary] == [
        (3, 1, 1, 1),
        (2, 3, 1, 0),
        (1, 4, 1, 0),
    ]
    assert [r["direction_hits"] for r in summary] == [2, 2, 1]
    assert [r["sector_hits"] for r in summary] == [2, 2, 1]
    assert [r["business"]["confirmed"] for r in summary] == [1, 2, 0]
    assert summary[2]["business"]["contradicted"] == 1
    assert all(r["blocks"] == 1 and r["relative_sector"]["mean_ci95"] is None for r in summary)
    assert summary[0]["relative_sector"]["mean"] == pytest.approx((0.01 + 0.14 - 0.04) / 3)
    # Adverse commercial outcomes do not delete the members or force a market loss.
    assert summary[2]["benchmark_hits"] == 1
    with pytest.raises(ValueError, match="Duplicate"):
        scorecard(rows + rows[:1])


def test_monthly_period_uses_actual_exit_instead_of_weekend_target():
    # Target 2025-11-30 is a Sunday. The first session is December 1.
    rows = synthetic_rows()
    with pytest.raises(ValueError, match="future month"):
        monthly_text(rows, "2026-01")
    dec = monthly_text(rows, "2025-12")
    assert "90d" in dec and "180d" in dec and "contradicted 1" in dec
    assert "30d · measured 1/3 · gaps 1 · unscored 1" in dec
    assert "positive" not in dec and "SECTOR" not in dec and "review-" not in dec
    assert monthly_text(rows, "2024-12") == ""
    panel = _market()
    panel["sessions"].insert(
        -1, dict(session="2025-12-01", open_at="2025-12-01T14:30Z", close_at="2025-12-01T21:00Z")
    )
    approval = _approval(approved_at="2025-10-31T16:00Z", direction="mixed")
    rows = evaluate([approval], [], panel, CUTOFF)
    assert rows[0]["target"] == "2025-11-30" and rows[0]["exit"] == "2025-12-01"
    assert not monthly_text(rows, "2025-11")
    assert "unscored 1" in monthly_text(rows, "2025-12")


def test_unrelated_nonoverlapping_cohorts_enable_reproducible_interval():
    sample = synthetic_rows()[0]
    rows = []
    for i in range(10):
        start = date(2020, 1, 1) + timedelta(days=60 * i)
        rows.append(
            sample
            | {
                "id": str(i),
                "entry": str(start),
                "exit": str(start + timedelta(days=30)),
                "issuers": (str(i),),
                "signed_sector_excess": i * 0.01,
            }
        )
    values = scorecard(rows)
    assert values[0]["blocks"] == 10
    low, high = values[0]["relative_sector"]["mean_ci95"]
    assert low < 0.045 < high
    assert scorecard(rows) == values
    rows[-1]["issuers"] = ("0",)
    assert scorecard(rows)[0]["relative_sector"]["mean_ci95"] is None


def test_week_audit_is_private_and_empty_weeks_stay_quiet():
    quiet = dict(
        monday=date(2025, 12, 22),
        expected=5,
        failed=0,
        eligible=0,
        approved=0,
        withdrawn=0,
        missed=0,
        unrated=0,
    )
    prior = WeekAudit(**quiet)
    assert not weekly_text(prior)
    current = quiet | {
        "monday": date(2025, 12, 29),
        "approved": 1,
        "withdrawn": 1,
        "unrated": 1,
        "eligible": 2,
        "missed": 1,
    }
    msg = weekly_text(WeekAudit(**current), prior)
    assert "2026-01-04 NY" in msg and "prior week +1" in msg and "Withdrawn 1" in msg
    assert "unavailable" in weekly_text(WeekAudit(**(current | {"gaps": 1})), prior)
    assert "pending" in weekly_text(WeekAudit(**(current | {"missed": None})), prior)
    with pytest.raises(ValueError):
        WeekAudit(**(current | {"missed": 4}))
    with pytest.raises(ValueError):
        WeekAudit(**(current | {"main_miss": "untrusted content"}))


def test_synthetic_cli_preserves_aggregate_boundary(capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["monitoring", "--synthetic"])
    main()
    data = json.loads(capsys.readouterr().out)
    assert data["cohort"] == "synthetic" and data["signals"] == 6
    assert "2025-12" in data["monthly_preview"] and "grouping" in data["weekly_preview"]
    assert "approval_refs" not in str(data) and "business_refs" not in str(data)


def test_backfilled_older_disclosure_does_not_overwrite_newer_contradiction():
    older = _review(
        published_at="2025-10-24T12:00:00Z",
        observed_at="2025-11-03T13:00:00Z",
        verdict="confirmed",
        ref="earlier",
    )
    rows = evaluate([_approval()], [_review(), older], _market(), CUTOFF)
    assert rows[1]["business"] == "contradicted"
    assert rows[1]["business_refs"] == ["review"]
