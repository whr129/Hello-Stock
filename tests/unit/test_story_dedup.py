from datetime import UTC, datetime

from news_agent.ingestion.dedupe import syndication_key
from news_agent.v2.models import MarketObservation
from news_agent.v2.theme_candidates import story_matches


def test_short_wire_claims_require_recognized_credits_and_keep_material_changes():
    title = "Orion AI Code Stolen By Hacker"
    first = syndication_key(title + " | Magic 93.7")
    assert first == title.lower()
    assert syndication_key(title) is None
    assert syndication_key(title + " | 55KRC", "https://55krc.iheart.com/a") == first
    assert syndication_key(title + " - Reuters") == first
    assert syndication_key(title + " | NewsTalk WMEQ | 106.3 & AM880") == first
    assert syndication_key(title + " | NewsTalk WMEQ | Jobs Cut 106.3") is None
    domain = title + " - Example.com"
    assert syndication_key(domain, "https://www.example.com/item") == first
    assert syndication_key(domain, "https://example.com.invalid/item") != first
    assert syndication_key(title + " | Analyst Reports New Losses") is None
    assert syndication_key(title + " - Orion denies theft") != first
    assert syndication_key("Correction: " + title + " | CNBC") is None
    assert syndication_key(title.replace("Stolen", "Not Stolen") + " | CNBC") != first
    now = datetime.now(UTC)
    rows = [
        (
            MarketObservation(
                id=i, title=title + suffix, revision=1, observed_at=now, metadata_json={}
            ),
            [],
        )
        for i, suffix in enumerate((" - Reuters", " – CNBC", " - Revenue drops 5%"))
    ]
    assert story_matches(rows, {})[0] == {1: (0, "hybrid")}
