from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from news_agent.v2.universe import UniverseInput, preview_universe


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


def test_import_order_and_fingerprint_are_stable():
    raw = roster_payload()
    first = UniverseInput.model_validate(raw)
    raw["members"][0]["market_cap"] = "100"
    raw["members"].reverse()
    second = UniverseInput.model_validate(raw)
    assert first.fingerprint() == second.fingerprint()
    assert first.members[0].issuer_id == "issuer-0000"
    assert first.members[0].market_cap == Decimal("100.00")
    assert first.effective_at == datetime(2026, 12, 1, tzinfo=UTC)
    preview = preview_universe(
        first, {"issuer-0000": ("OLD", "Retail", ()), "gone": ("G", "Tech", ())}
    )
    assert preview["changed"] == ["issuer-0000"]
    assert preview["removed"] == ["gone"]
    assert len(preview["added"]) == 499


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p["members"].pop(),
        lambda p: p["members"][0].update(issuer_id="issuer-0001"),
        lambda p: p["members"][0].update(aliases=["TEST1"]),
        lambda p: p["members"][0].update(market_cap="NaN"),
        lambda p: p["members"][0].update(market_cap="0"),
        lambda p: p["members"][0].update(valuation_date="2026-12-02"),
        lambda p: p["members"][0].update(security_type="fund"),
        lambda p: p["members"][0].update(exchange="NYSE"),
        lambda p: p.update(currency="CAD"),
        lambda p: p.update(effective_at="2026-12-01T00:00:00"),
    ],
)
def test_invalid_or_partial_roster_is_rejected(mutation):
    payload = roster_payload()
    mutation(payload)
    with pytest.raises(ValidationError):
        UniverseInput.model_validate(payload)


def test_top_500_selection_resolves_the_cutoff_tie_by_issuer():
    raw = roster_payload()
    raw["members"].append(
        dict(raw["members"][0], issuer_id="largest", ticker="LGE", market_cap="101")
    )
    roster = UniverseInput.model_validate(raw)
    assert len(roster.members) == 500
    assert roster.members[0].ticker == "LGE"
    assert roster.members[-1].issuer_id == "issuer-0498"
