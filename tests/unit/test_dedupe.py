from news_agent.ingestion.dedupe import content_hash


def test_content_hash_ignores_formatting_but_detects_revisions() -> None:
    original = content_hash("Big News", "First report")
    assert content_hash("  BIG   News ", "first report ") == original
    assert content_hash("Big News", "Corrected report") != original
