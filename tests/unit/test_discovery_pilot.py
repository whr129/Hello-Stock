"""The calendar and census, never the observed reports, define the optical pilot."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

from news_agent.evaluation.discovery.pilot import Manifest, evaluate, main

PACK = Path(__file__).parents[1] / "evaluation/discovery/pilot"
DIGEST = "3deb2c0312ea8a21b9e594b444c71dfc251a09c2f59e415b0d897f3779718706"


@pytest.fixture
def trial():
    # Invented rows exercise the prospective screen without recording any owner data.
    manifest = json.loads((PACK / "manifest.json").read_bytes())
    manifest["dataset"] = "prospective"
    rows = []
    audits = []
    for i, stamp in enumerate(manifest["dates"]):
        key = f"development-{i}"
        cutoff = stamp + ("T23:00:00Z" if i < 5 else "T22:00:00Z")
        slot = dict(
            card_id=f"card-{i}",
            development_id=key,
            rating="useful",
            material_claims=1,
            supported_claims=1,
        )
        rows.append(
            dict(
                cutoff=cutoff,
                status="complete",
                slots=[slot],
                reversals=[],
                provider_usd="0.05",
                other_usd="0.01",
                review_minutes=2,
            )
        )
        audits.append(
            dict(
                cutoff=cutoff,
                complete=True,
                coverage_gaps=0,
                critical_failures=0,
                eligible=[key],
                reversals=[],
            )
        )
    return manifest, rows, audits


def record(path: Path, manifest: dict, rows: list, audits: list) -> str:
    raw = json.dumps(manifest).encode()
    digest = hashlib.sha256(raw).hexdigest()
    (path / "manifest.json").write_bytes(raw)
    for filename, data in (("sessions.json", rows), ("audit.json", audits)):
        (path / filename).write_text(json.dumps(dict(manifest_sha256=digest, rows=data)))
    return digest


def test_cli_keeps_planted_failures_and_prints_only_aggregates(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["pilot", str(PACK), "--manifest-sha256", DIGEST])
    main()
    output = capsys.readouterr().out
    assert not any(x in output for x in ("2025", "renamed", "withdrawal", "fixture", DIGEST))
    report = json.loads(output)
    assert report["dataset"] == "synthetic" and report["screen"] == "inconclusive"
    m = report["metrics"]
    assert m["expected_sessions"] == 20 and m["complete_sessions"] == 17
    assert m["failed_sessions"] == m["missing_sessions"] == m["incomplete_sessions"] == 1
    assert m["verified_quiet_sessions"] == 13 and m["abstentions"] == 14
    assert m["eligible_developments"] == 6 and m["eligible_not_verified"] == 3
    assert m["unrated_first_appearances"] == m["already_knew"] == 1
    assert m["useful_ratings"] == 2 and m["useful_discoveries"] == 1
    assert m["useful_share"] == m["repeat_share"] == 1 / 5
    assert m["material_claims"] == 10 and m["evidence_support"] == 0.9
    assert m["required_reversals"] == m["missed_reversals"] == 1
    assert m["unknown_cost_sessions"] == 2 and m["known_provider_usd"] == 0.18
    assert m["total_usd"] is m["cost_per_useful_usd"] is m["over_budget"] is None


def test_first_display_in_calendar_order_owns_rating_credit(tmp_path, trial):
    manifest, rows, audits = trial
    rows[0]["slots"][0]["rating"] = None
    rows[1]["slots"][0]["development_id"] = "development-0"
    audits[1]["eligible"] = ["development-0"]
    rows[2]["slots"].append(rows[2]["slots"][0])
    digest = record(tmp_path, manifest, rows[::-1], audits[::-1])
    report = evaluate(tmp_path, digest)
    assert report["screen"] == "inconclusive"
    m = report["metrics"]
    assert m["first_appearances"] == 19 and m["repeats"] == 2
    assert m["unrated_first_appearances"] == 1 and m["useful_share"] == 18 / 21


def test_thresholds_and_no_automatic_progression(tmp_path, trial):
    manifest, rows, audits = trial
    for row in rows[:8]:
        row["slots"][0]["rating"] = "irrelevant"
    rows[0]["slots"][0]["supported_claims"] = 0
    report = evaluate(tmp_path, record(tmp_path, *trial))
    m = report["metrics"]
    assert m["useful_share"] == 0.6 and m["evidence_support"] == 0.95
    assert m["total_usd"] == 1.20 and m["cost_per_useful_usd"] == pytest.approx(0.10)
    assert report["screen"] == "independent_review_required"
    rows[1]["slots"][0]["supported_claims"] = 0
    assert evaluate(tmp_path, record(tmp_path, *trial))["screen"] == "revise_or_stop"
    rows[1]["slots"][0]["supported_claims"] = 1
    rows[8]["slots"][0]["rating"] = "already_knew"
    assert evaluate(tmp_path, record(tmp_path, *trial))["screen"] == "revise_or_stop"
    rows[8]["slots"][0]["rating"] = "useful"
    for i in (1, 2):
        rows[i]["slots"] = rows[0]["slots"]
        audits[i]["eligible"] = audits[0]["eligible"]
    rows[0]["slots"][0]["supported_claims"] = 1
    report = evaluate(tmp_path, record(tmp_path, *trial))
    assert report["metrics"]["repeat_share"] == 0.10
    assert report["screen"] == "revise_or_stop"
    manifest["dataset"] = "synthetic"
    assert evaluate(tmp_path, record(tmp_path, *trial))["screen"] == "inconclusive"


@pytest.mark.parametrize(
    "issue",
    [
        "missing",
        "incomplete",
        "failed",
        "missing_audit",
        "coverage_gaps",
        "audit_incomplete",
        "critical_failures",
        "reversal",
        "provider_usd",
        "other_usd",
        "review_minutes",
        "unsupported_review",
        "empty_census",
        "quiet",
        "no_claims",
    ],
)
def test_missing_information_is_inconclusive_even_with_good_ratios(tmp_path, trial, issue):
    _, rows, audits = trial
    if issue == "missing":
        rows.pop()
    elif issue in ("incomplete", "failed"):
        rows[0]["status"] = issue
    elif issue == "missing_audit":
        audits.pop()
    elif issue in ("coverage_gaps", "critical_failures"):
        audits[0][issue] = 1
    elif issue == "audit_incomplete":
        audits[0]["complete"] = False
    elif issue == "reversal":
        audits[0]["reversals"] = ["outside-the-slots"]
        rows[1]["reversals"] = ["outside-the-slots"]
    elif issue == "unsupported_review":
        rows[0]["slots"][0]["supported_claims"] = None
    elif issue in ("empty_census", "quiet"):
        for row, audit in zip(rows, audits, strict=True):
            audit["eligible"] = []
            if issue == "quiet":
                row.update(status="quiet", slots=[])
    elif issue == "no_claims":
        for row in rows:
            row["slots"][0].update(material_claims=0, supported_claims=0)
    else:
        rows[0][issue] = None
    report = evaluate(tmp_path, record(tmp_path, *trial))
    assert report["screen"] == "inconclusive"
    m = report["metrics"]
    if issue == "reversal":
        assert m["missed_reversals"] == m["unexpected_reversals"] == 1
    if issue in ("quiet", "no_claims", "unsupported_review"):
        assert m["evidence_support"] is None
    if issue == "quiet":
        assert m["verified_quiet_sessions"] == 20
        assert m["useful_share"] is m["repeat_share"] is m["cost_per_useful_usd"] is None


@pytest.mark.parametrize("gap", [{"complete": False}, {"coverage_gaps": 1}])
def test_provisional_census_cannot_establish_useful_share(tmp_path, trial, gap):
    _, _, audits = trial
    for audit in audits:
        audit.update(gap)
    report = evaluate(tmp_path, record(tmp_path, *trial))
    m = report["metrics"]
    assert report["screen"] == "inconclusive"
    assert m["eligible_developments"] == m["eligible_not_verified"] == 20
    assert m["useful_discoveries"] == 0 and m["useful_share"] is None

    audits[0].update(complete=True, coverage_gaps=0, eligible=[])
    assert evaluate(tmp_path, record(tmp_path, *trial))["metrics"]["useful_share"] is None
    audits[0]["eligible"] = ["unseen"]
    assert evaluate(tmp_path, record(tmp_path, *trial))["metrics"]["useful_share"] == 0.0


def test_fee_limit_is_exact_and_failed_cost_is_kept(tmp_path, trial):
    _, rows, _ = trial
    rows[0]["provider_usd"] = "0.05000001"
    report = evaluate(tmp_path, record(tmp_path, *trial))
    assert report["screen"] == "revise_or_stop"
    rows[0]["status"] = "failed"
    report = evaluate(tmp_path, record(tmp_path, *trial))
    assert report["metrics"]["over_budget"] is True and report["metrics"]["displayed_slots"] == 20
    assert report["screen"] == "inconclusive"


def test_manifest_binding_and_calendar_validation(tmp_path, trial):
    manifest, rows, audits = trial
    digest = record(tmp_path, *trial)
    manifest["roster_id"] = "changed"
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Frozen manifest"):
        evaluate(tmp_path, digest)
    replacement = hashlib.sha256((tmp_path / "manifest.json").read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="Mixed trial"):
        evaluate(tmp_path, replacement)
    dates = manifest["dates"]
    for invalid in (dates[:-1], dates[::-1], dates[:19] + dates[:1], dates[:19] + ["2025-03-29"]):
        with pytest.raises(ValueError):
            Manifest.model_validate_json(json.dumps(dict(manifest, dates=invalid)))
    manifest["frozen_at"] = rows[0]["cutoff"]
    with pytest.raises(ValueError):
        evaluate(tmp_path, record(tmp_path, manifest, rows, audits))


@pytest.mark.parametrize(
    "cutoff",
    [
        "2025-03-10T18:00:00",
        "2025-03-10T18:00:00-05:00",
        "2025-03-11T18:00:00-04:00",
        "2025-03-31T18:00:00-04:00",
    ],
)
def test_no_naive_wrong_dst_duplicate_or_replacement_cutoff(tmp_path, trial, cutoff):
    trial[1][5]["cutoff"] = cutoff
    with pytest.raises(ValueError):
        evaluate(tmp_path, record(tmp_path, *trial))


@pytest.mark.parametrize("error", ["slots", "claim", "quiet", "key", "reversal", "cost"])
def test_invalid_records_never_leak_in_cli_errors(tmp_path, trial, monkeypatch, capsys, error):
    _, rows, audits = trial
    slot = rows[0]["slots"][0]
    slot["card_id"] = "private-owner-identifier"
    if error == "slots":
        rows[0]["slots"] *= 3
    elif error == "claim":
        slot["supported_claims"] = 2
    elif error == "quiet":
        rows[0]["status"] = "quiet"
    elif error == "key":
        rows[1]["slots"][0]["card_id"] = slot["card_id"]
    elif error == "reversal":
        audits[0]["reversals"] = ["private-reversal"] * 2
    else:
        rows[0]["provider_usd"] = -1
    digest = record(tmp_path, *trial)
    monkeypatch.setattr(sys, "argv", ["pilot", str(tmp_path), "--manifest-sha256", digest])
    with pytest.raises(SystemExit):
        main()
    output = capsys.readouterr()
    assert not output.out and "Cannot score" in output.err and "private" not in output.err


def test_empty_rows_preserve_required_reversals_and_cannot_claim_quiet(tmp_path, trial):
    manifest, _, audits = trial
    audits[0]["reversals"] = ["needed"]
    digest = record(tmp_path, manifest, [], audits)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    report = evaluate(tmp_path, digest)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    m = report["metrics"]
    assert report["screen"] == "inconclusive"
    assert m["missing_sessions"] == m["unknown_cost_sessions"] == 20
    assert m["verified_quiet_sessions"] == m["abstentions"] == 0
    assert m["unknown_reversals"] == 1 and m["missed_reversals"] == 0


def test_unknown_repeat_rating_is_visible_and_reversal_does_not_cost_a_slot(tmp_path, trial):
    _, rows, audits = trial
    rows[1]["slots"].append(dict(rows[0]["slots"][0], rating=None))
    rows[1]["reversals"] = audits[1]["reversals"] = ["handled"]
    report = evaluate(tmp_path, record(tmp_path, *trial))
    assert report["screen"] == "independent_review_required"
    m = report["metrics"]
    assert m["unrated_slots"] == 1 and m["unrated_first_appearances"] == 0
    assert m["displayed_slots"] == 21 and m["missed_reversals"] == 0


def test_prospective_future_cutoffs_are_not_observations(tmp_path, trial):
    manifest, rows, _ = trial
    # The 400-year Gregorian cycle preserves the weekday and DST rule.
    manifest["dates"] = [d.replace("2025", "2425") for d in manifest["dates"]]
    rows[0]["cutoff"] = rows[0]["cutoff"].replace("2025", "2425")
    with pytest.raises(ValueError, match="Future session"):
        evaluate(tmp_path, record(tmp_path, manifest, rows[:1], []))
