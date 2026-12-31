import hashlib
import json

import pytest


def roster_payload():
    return {
        "list_version": "synthetic-2026-12-01",
        "effective_at": "2026-12-01T00:00:00Z",
        "source": "Synthetic unit test",
        "currency": "USD",
        "members": [
            {
                "issuer_id": f"issuer-{i:04}",
                "ticker": f"TEST{i}",
                "name": f"Company {i}",
                "industry": "Retail",
                "market_cap": "100.00",
                "valuation_date": "2026-11-30",
                "exchange": "NASDAQ",
                "security_type": "operating_company",
            }
            for i in range(500)
        ],
    }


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
