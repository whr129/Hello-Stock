import json
from pathlib import Path
from urllib.parse import urlsplit

SOURCE_PACK_PATH = Path("docs/market-research/default-sources.json")


def test_default_source_pack_parses_and_has_required_fields() -> None:
    sources = json.loads(SOURCE_PACK_PATH.read_text())

    assert len({row["name"] for row in sources}) == len(sources)
    assert {row["config"]["pipeline_tier"] for row in sources} == {
        "breaking_resources", "daily_resources",
    }
    assert {"macro", "policy", "regulatory", "energy", "commodities", "market_news"} <= {
        row["category"] for row in sources
    }
    for row in sources:
        assert row["name"].strip() and row["category"].strip()
        assert 0 <= row["trust_score"] <= 1
        if row["provider"] == "rss":
            url = row["feed_url"]
            assert url.startswith("https://")
            assert "sec.gov" not in url and "www.cftc.gov/RSS/" not in url
        else:
            assert row["provider"] in {"alpha_vantage", "finnhub", "polygon"}
            assert isinstance(row["external_account"], str)
        for key in ("max_items", "max_item_age_hours", "fetch_interval_seconds"):
            assert type(row["config"][key]) is int and row["config"][key] > 0


def test_additional_publishers_collect_without_entering_paid_alert_review() -> None:
    hosts = {
        "www.investors.com",
        "feeds.content.dowjones.io",
        "www.cbsnews.com",
        "www.thestreet.com",
        "www.theguardian.com",
        "techcrunch.com",
        "semiengineering.com",
    }
    sources = json.loads(SOURCE_PACK_PATH.read_text())
    rows = [r for r in sources if urlsplit(r.get("feed_url", "")).hostname in hosts]
    assert sorted(urlsplit(r["feed_url"]).hostname for r in rows) == sorted(hosts)
    for row in rows:
        config = row["config"]
        assert row["provider"] == "rss"
        assert config["discovery_enabled"] is True
        assert config["alert_enabled"] is config["research_enabled"] is False
        assert config["pipeline_tier"] == "breaking_resources"
        assert config["fetch_interval_seconds"] == 1800
        assert 0 < config["max_items"] <= 25
        assert 0 < config["max_item_age_hours"] <= 72
