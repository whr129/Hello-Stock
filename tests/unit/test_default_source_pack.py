import json
from pathlib import Path
from urllib.parse import urlsplit

SOURCE_PACK_PATH = Path("docs/market-research/default-sources.json")


def test_default_source_pack_parses_and_has_required_fields() -> None:
    sources = json.loads(SOURCE_PACK_PATH.read_text())

    assert isinstance(sources, list)
    assert sources

    seen_names: set[str] = set()
    categories: set[str] = set()
    for source in sources:
        assert isinstance(source, dict)
        assert isinstance(source.get("name"), str) and source["name"].strip()
        assert source["name"] not in seen_names
        seen_names.add(source["name"])

        provider = source.get("provider")
        assert provider in {"rss", "alpha_vantage", "finnhub", "polygon"}
        if provider == "rss":
            assert isinstance(source.get("feed_url"), str) and source["feed_url"].startswith(
                "https://"
            )
        else:
            assert isinstance(source.get("external_account"), str)
        assert isinstance(source.get("category"), str) and source["category"].strip()
        categories.add(source["category"])

        trust_score = source.get("trust_score")
        assert isinstance(trust_score, int | float)
        assert 0 <= trust_score <= 1

        config = source.get("config")
        assert isinstance(config, dict)
        assert isinstance(config.get("max_items"), int)
        assert isinstance(config.get("max_item_age_hours"), int)
        assert isinstance(config.get("fetch_interval_seconds"), int)
        assert config.get("pipeline_tier") in {"breaking_resources", "daily_resources"}

    assert {
        "macro",
        "policy",
        "regulatory",
        "energy",
        "commodities",
        "market_news",
    }.issubset(categories)

    for row in sources:
        assert "sec.gov" not in row.get("feed_url", "")
        assert "www.cftc.gov/RSS/" not in row.get("feed_url", "")
    assert any(row["config"]["pipeline_tier"] == "breaking_resources" for row in sources)
    assert any(
        (source.get("config") or {}).get("pipeline_tier") == "daily_resources" for source in sources
    )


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
