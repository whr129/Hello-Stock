from news_agent.ingestion.dedupe import content_hash, exact_content_key


def test_content_hash_ignores_formatting_but_detects_revisions() -> None:
    original = content_hash("Big News", "First report")
    assert content_hash("  BIG   News ", "first report ") == original
    assert content_hash("Big News", "Corrected report") != original


def test_exact_copy_key_requires_both_fields_and_preserves_material_differences() -> None:
    original = exact_content_key("Earnings", "Net profit was 10%.")
    assert original and original == exact_content_key(" EARNINGS ", "Net  profit\nwas 10%.")
    assert original != exact_content_key("Earnings", "Net profit was -10%.")
    assert original != exact_content_key("Q2 earnings", "Net profit was 10%.")
    assert exact_content_key("Q1|Q2", "Q3") != exact_content_key("Q1", "Q2|Q3")
    assert exact_content_key("Earnings", None) is None
    assert exact_content_key("Earnings", "  ") is None
    assert exact_content_key("Earnings", " earnings ") is None
    assert exact_content_key("", "Net profit was 10%.") is None
