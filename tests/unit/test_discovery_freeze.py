"""R0 frozen V2 output and coverage controls, without providers."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from news_agent.discovery.coverage import Company, Policy, Roster
from news_agent.evaluation.v2_replies import run_suite
from news_agent.v2.ranking import ranked_companies

PACK = Path(__file__).parents[1] / "evaluation/discovery/optical"
MANIFEST = json.loads((PACK / "manifest.json").read_text())
NOW = datetime(2026, 5, 10, tzinfo=UTC)


async def test_frozen_v2_outputs():
    for name, digest in MANIFEST["files"].items():
        assert hashlib.sha256((PACK / name).read_bytes()).hexdigest() == digest
    six = json.loads((PACK / "six.json").read_text())
    result = ranked_companies(
        six["members"], six["events"], checked_ids={m["issuer_id"] for m in six["members"]}
    )
    assert json.dumps(result, sort_keys=True) == json.dumps(six["expected"], sort_keys=True)
    cases = (await run_suite())["cases"]
    assert (
        hashlib.sha256(
            json.dumps(cases, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        == MANIFEST["v2_replies"]
    )


def roster(n: int, verified: int) -> Roster:
    companies = []
    sources = []
    for i in range(n):
        companies.append(
            Company(
                issuer=str(i),
                name=str(i),
                ticker=f"SIM{i}",
                role="seller" if i else "buyer",
                industry="test",
                domicile="US",
                operating=True,
                exchange="NYSE" if i % 2 else "NASDAQ",
                status="verified" if i < verified else "discovery_only",
            )
        )
        if i < verified:
            sources.append(
                Policy(
                    source=str(i),
                    issuer=str(i),
                    host=f"{i}.invalid",
                    path="/releases/",
                    publisher=str(i),
                    rights_ref="synthetic",
                    valid_from=NOW,
                    expires=NOW.replace(year=2027),
                    uses={"fetch", "store", "quote"},
                    quote_limit=200,
                )
            )
    return Roster(
        version=f"fixture-{verified}", effective=NOW, companies=companies, sources=sources
    )


def test_coverage_control_enrollment_and_outage():
    original = roster(100, 9)
    clean = {str(i) for i in range(10)}
    old = original.audit(NOW, clean)
    assert old["membership"] == {"verified": 9, "discovery_only": 91}
    assert roster(100, 10).audit(NOW, clean)["membership"] == {"verified": 10, "discovery_only": 90}
    assert old == original.audit(NOW, clean)
    assert not roster(12, 3).audit(NOW, {"1", "2"}, optical=True)["three_possible"]
    with pytest.raises(ValueError):
        roster(150, 3)
    with pytest.raises(ValueError):
        roster(149, 3).audit(NOW, set(), optical=True)
    with pytest.raises(ValueError):
        Roster(**(original.model_dump() | {"sources": ()}))
    with pytest.raises(ValueError):
        Roster(**(original.model_dump() | {"companies": [original.companies[0]] * 2}))
    policy = original.sources[0]
    assert not policy.allows(NOW, "model")
    assert not policy.allows(policy.expires, "quote")
    assert policy.admits("https://0.invalid/releases/x", NOW)
    for url in [
        "https://0.invalid/releases/%2e%2e/x",
        "https://fake.0.invalid/releases/x",
        "https://user@0.invalid/releases/x",
        "https://0.invalid/releases/x?private=1",
    ]:
        assert not policy.admits(url, NOW)
