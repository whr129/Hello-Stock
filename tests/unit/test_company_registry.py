"""The bundled starter data preserves the deployed matching scope and feed identities."""

import pytest

from news_agent.v2.feed_catalog import ISSUER_FEEDS
from news_agent.v2.registry import DEFAULT_REGISTRY, Company, Registry


def test_starter_registry_preserves_headline_references_and_resolves_every_official_feed():
    registry = Registry.model_validate_json(DEFAULT_REGISTRY.read_bytes())
    assert len(registry.members) == 100
    assert registry.manifest()["scope_id"] == (
        "b9782465d864b009632b4a90b5fe100a639c7cc3b0c0bad0dd723fdb2593964d"
    )
    assert {m.ticker: m.official_feed for m in registry.members if m.official_feed} == {
        ticker: data[0] for ticker, data in ISSUER_FEEDS.items()
    }
    assert all(m.keywords and m.industry for m in registry.members)
    assert registry.find("Nvidia") == registry.find("$nvda")
    assert "HBM" in registry.find("mu").keywords
    assert registry.find("HBM") is None
    assert registry.find("MSFT").official_feed == ISSUER_FEEDS["MSFT"][0]
    assert registry.find("AAPL").official_feed is None


def test_reassigned_tickers_and_conflicting_names_never_identify_an_official_source():
    other = Company(issuer_id="other", ticker="NVDA", name="Unrelated")
    assert other.official_feed is None
    with pytest.raises(ValueError, match="Ambiguous"):
        Registry(members=[other, Company(issuer_id="new", ticker="NEW", name="nvda")])
    with pytest.raises(ValueError, match="Duplicate issuer"):
        Registry(members=[other, other.model_copy(update={"ticker": "NEW", "name": "New"})])
    with pytest.raises(ValueError, match="Duplicate ticker or alias"):
        Registry(members=[other.model_copy(update={"aliases": ["NVDA"]})])
