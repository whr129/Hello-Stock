from datetime import UTC, datetime, timedelta

from news_agent.ingestion.dedupe import syndication_key
from news_agent.v2.models import MarketObservation
from news_agent.v2.registry import Company, Registry
from news_agent.v2.theme_candidates import story_matches


def test_title_only_groups_require_matching_financial_claim_even_with_dense_similarity():
    registry = Registry(
        members=[
            Company(issuer_id="a", ticker="OCOR", name="Orion"),
            Company(issuer_id="b", ticker="SCOR", name="Sirius"),
        ]
    )
    now = datetime.now(UTC)
    title = "Orion raises Q3 revenue guidance to $5 billion"
    rewrite = "OCOR lifts third-quarter sales forecast to $5 billion"
    titles = [
        title,
        rewrite,
        rewrite.replace("$5", "$6"),
        rewrite.replace("third", "fourth"),
        rewrite.replace("lifts", "cuts"),
        rewrite.replace("OCOR", "Sirius"),
        rewrite.replace("$5", "-$5"),
        "Correction: " + title,
        rewrite.replace("lifts", "may lift"),
        rewrite,
        rewrite,
        rewrite,
    ]
    rows = [
        (
            MarketObservation(
                id=i,
                title=t,
                revision=2 if i == 9 else 1,
                observed_at=now + timedelta(hours=37 if i == 10 else 0),
                metadata_json={"fiscal_period": "2025"} if i == 11 else {},
            ),
            [],
        )
        for i, t in enumerate(titles)
    ]
    # No lexical overlap supplied. The local title vector must retrieve the first rewrite.
    groups, stats = story_matches(rows, {i: [0] for i in range(2, len(rows))}, registry)
    assert groups == {1: (0, "hybrid")}
    assert stats["hybrid_copies"] == 1
    assert stats["exact_copies"] == 0


def test_syndication_suffixes_preserve_complete_claims():
    title = "Orion Announces New Chip Factory After Winning A $5 Billion Contract"
    key = syndication_key(title)
    assert key
    for suffix in ("Magic 93.7", "News/Talk 1130 WISN", "X101.5", "KIIX AM 1410", "CNBC"):
        assert syndication_key(title + " | " + suffix) == key
    for suffix in (
        "Revenue Falls 10%",
        "No Contract",
        "Correction",
        "Revenue Grows 95.1",
        "Radio 93.7 Reports Breach",
        "Radio 93.7 Losses",
        "100 Workers Displaced",
        "Radio 93.7 Drops 20 Jobs",
        "9 AM trading halted",
        "Output reaches 98.2 tons",
        "WMT sued over fraud",
        "KKR halts funding",
        "News Radio 93.7 2027",
        "2026 Outlook",
        "Q3 Earnings",
        "Unrecognized Title",
    ):
        assert syndication_key(title + " | " + suffix) is None
    assert syndication_key("Orion Earnings | CNBC") is None
    assert syndication_key(title + "… | CNBC") is None
    assert syndication_key("Correction: " + title + " | CNBC") is None
    assert syndication_key(title.replace("$5", "-$5") + " | CNBC") != key
    branded = title + " | Fictional Wave"
    assert syndication_key(branded, "https://fictionalwave.iheart.com/story") == key
    assert syndication_key(branded, "https://fictionalwave.iheart.com.example.org/") is None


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


def test_syndication_groups_only_compatible_claims_and_preserves_revisions():
    now = datetime.now(UTC)
    title = "Orion Announces New Chip Factory After Winning A $5 Billion Contract"
    rows = []
    for i, (suffix, body, changes) in enumerate(
        (
            ("Magic 93.7", "", {}),
            ("News/Talk 1130 WISN", "", {}),
            ("CNBC", "The contract is under investigation.", {}),
            ("X101.5", "", {"revision": 2}),
            ("KIIX AM 1410", "", {"metadata_json": {"tickers": ["OTHER"]}}),
            ("93.7 NOW", "", {"observed_at": now + timedelta(hours=37)}),
        )
    ):
        rows.append(
            (
                MarketObservation(
                    **dict(
                        id=i,
                        title=title + " | " + suffix,
                        excerpt=body or None,
                        revision=1,
                        observed_at=now,
                        metadata_json={"tickers": ["OCOR"]},
                    )
                    | changes
                ),
                [],
            )
        )
    groups, _ = story_matches(rows, {})
    assert groups == {1: (0, "hybrid")}


def test_syndicated_burst_groups_even_when_shared_terms_exceed_vector_posting_limit():
    now = datetime.now(UTC)
    headline = "Orion Announces New Chip Factory After Winning A $5 Billion Contract"
    rows = [
        (
            MarketObservation(
                id=i,
                title=headline + f" | Radio {90 + i / 10:.1f}",
                revision=1,
                observed_at=now,
                metadata_json={"tickers": ["OCOR"]},
            ),
            [],
        )
        for i in range(64)
    ]
    groups, stats = story_matches(rows, {})
    assert len(groups) == stats["hybrid_copies"] == 63
    assert all(root == 0 for root, _ in groups.values())
    assert len({row.title for row, _ in rows}) == 64
