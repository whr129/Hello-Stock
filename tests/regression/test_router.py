
from news_agent.agent.router import (
    extract_stock_symbols,
)


def test_ticker_extraction_ignores_acronyms_but_keeps_explicit_symbols() -> None:
    assert extract_stock_symbols("AI CEO research for GooG") == ["GOOG"]
