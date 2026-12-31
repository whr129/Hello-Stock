import json
from pathlib import Path
from urllib.parse import urlsplit

SOURCE_PACK_PATH = Path("docs/market-research/default-sources.json")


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
