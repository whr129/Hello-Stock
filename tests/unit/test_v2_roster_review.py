import hashlib
import json

import pytest
from test_v2_universe import roster_payload

from news_agent.v2.roster_review import Review, review_roster


def inputs():
    candidate = json.dumps(roster_payload()).encode()
    review = {
        "candidate_sha256": hashlib.sha256(candidate).hexdigest(),
        "reviewer": "Synthetic reviewer",
        "reviewed_at": "2026-12-01T12:00:00Z",
        "foreign_issuer_policy": "us_domiciled_only",
        "coverage_url": "https://example.com/coverage",
        "coverage_and_exclusions": "Synthetic complete exchange coverage",
        "evidence": [
            {
                "issuer_id": f"issuer-{i:04}",
                "valuation_date": "2026-11-30",
                "listing_date": "2026-12-01",
                "valuation_basis": "issuer_total_usd",
                "domicile_country": "US",
                "operating_company": True,
                "valuation_url": "https://example.com/valuation",
                "listing_url": "https://example.com/listings",
                "classification_url": "https://example.com/industry",
                "domicile_url": "https://example.com/domicile",
            }
            for i in range(500)
        ],
    }
    return candidate, review


def test_review_requires_provenance_and_exact_input():
    candidate, review = inputs()
    assert review_roster(candidate)["gaps"] == ["missing_evidence_manifest"]
    assert review_roster(candidate, review)["ready_for_import"]
    assert not review_roster(candidate + b" ", review)["ready_for_import"]
    review["evidence"].pop()
    assert "evidence_must_cover_every_input_issuer" in review_roster(candidate, review)["gaps"]


def test_focused_review_requires_exact_size_and_dated_common_share_evidence():
    candidate, review = inputs()
    row = review["evidence"][0]
    row.update(valuation_basis="common_equity_estimate_usd", shares_as_of="2026-11-01",
               shares_url="https://example.com/issuer-report")
    assert "issuer-0000:estimate_cannot_select_top_500" in review_roster(candidate, review)["gaps"]
    raw = json.loads(candidate)
    raw.update(focus_size=6, members=raw["members"][:6])
    review["evidence"] = review["evidence"][:6]
    candidate = json.dumps(raw).encode()
    review["candidate_sha256"] = hashlib.sha256(candidate).hexdigest()
    assert review_roster(candidate, review)["ready_for_import"]
    for invalid in (5, 7, 0, True, None):
        assert "invalid_universe_payload" in review_roster(
            json.dumps(raw | {"focus_size": invalid}).encode()
        )["gaps"]
    row["shares_as_of"] = "2026-12-01"
    assert "issuer-0000:future_share_count" in review_roster(candidate, review)["gaps"]
    del row["shares_url"]
    assert "issuer-0000:missing_share_count_evidence" in review_roster(candidate, review)["gaps"]


def test_review_does_not_promote_provisional_data():
    candidate, review = inputs()
    raw = json.loads(candidate)
    raw["members"][0]["security_type"] = "candidate_operating_company"
    assert not review_roster(json.dumps(raw).encode(), review)["ready_for_import"]


def test_aliases_and_dates_require_consistent_evidence():
    candidate, review = inputs()
    raw = json.loads(candidate)
    raw["members"][0]["aliases"] = ["CLASSB"]
    candidate = json.dumps(raw).encode()
    review["candidate_sha256"] = hashlib.sha256(candidate).hexdigest()
    report = review_roster(candidate, review)
    assert report["gaps"] == ["issuer-0000:share_class_evidence_missing"]
    review["evidence"][0]["share_class_url"] = "https://example.com/classes"
    review["evidence"][0]["listing_date"] = "2026-12-02"
    assert not review_roster(candidate, review)["ready_for_import"]


@pytest.mark.parametrize("change", [
    {"reviewed_at": "2026-12-01T12:00:00"},
    {"foreign_issuer_policy": "undecided"},
    {"coverage_url": "https://user:password@example.com/"},
])
def test_invalid_review_contract(change):
    _, review = inputs()
    review.update(change)
    with pytest.raises(ValueError):
        Review.model_validate(review)


def test_us_listing_does_not_satisfy_us_domicile_policy():
    candidate, review = inputs()
    review["evidence"][0]["domicile_country"] = "GB"
    assert "issuer-0000:outside_domicile_policy" in review_roster(candidate, review)["gaps"]


def test_all_candidates_require_review_even_below_cutoff():
    candidate, review = inputs()
    raw = json.loads(candidate)
    raw["members"].append(dict(raw["members"][0], issuer_id="issuer-9999", ticker="LOW"))
    candidate = json.dumps(raw).encode()
    review["candidate_sha256"] = hashlib.sha256(candidate).hexdigest()
    assert "evidence_must_cover_every_input_issuer" in review_roster(candidate, review)["gaps"]


def test_cli_refuses_unreviewed_export_and_preserves_existing_files(tmp_path, monkeypatch):
    from news_agent.v2.roster_review import main

    candidate, review = inputs()
    source, manifest, target = (tmp_path / n for n in ("roster.json", "review.json", "out.json"))
    source.write_bytes(candidate)
    manifest.write_text(json.dumps(review))
    monkeypatch.setattr("sys.argv", ["review", str(source), "--output", str(target)])
    with pytest.raises(SystemExit) as stopped:
        main()
    assert stopped.value.code == 2 and not target.exists()
    monkeypatch.setattr("sys.argv", [
        "review", str(source), "--review", str(manifest), "--output", str(target)
    ])
    main()
    original = target.read_bytes()
    with pytest.raises(SystemExit):
        main()
    assert target.read_bytes() == original and source.read_bytes() == candidate


async def test_activation_checks_evidence_before_database_access(tmp_path):
    from argparse import Namespace

    from news_agent.v2.universe import _run

    candidate, review = inputs()
    source = tmp_path / "candidate.json"
    source.write_bytes(candidate)
    args = Namespace(apply=True, activate=True, seed_themes=False, file=source, review=None)
    with pytest.raises(ValueError, match="manifest"):
        await _run(args)
    args.review = tmp_path / "review.json"
    args.review.write_text(json.dumps(review))
    source.write_bytes(candidate + b" ")
    with pytest.raises(ValueError, match="incomplete"):
        await _run(args)


def test_review_requires_comparable_valuations_even_if_dates_match_manifest():
    candidate, review = inputs()
    raw = json.loads(candidate)
    raw["members"][-1]["valuation_date"] = "2026-06-30"
    candidate = json.dumps(raw).encode()
    review["candidate_sha256"] = hashlib.sha256(candidate).hexdigest()
    review["evidence"][-1]["valuation_date"] = "2026-06-30"
    result = review_roster(candidate, review)
    assert not result["ready_for_import"] and "mixed_valuation_dates" in result["gaps"]
