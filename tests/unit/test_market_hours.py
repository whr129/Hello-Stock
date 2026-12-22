from datetime import datetime
from zoneinfo import ZoneInfo

from news_agent.markets.hours import is_us_market_open

ET = ZoneInfo("America/New_York")


def test_market_closed_on_holiday() -> None:
    assert is_us_market_open(datetime(2026, 1, 1, 10, 0, tzinfo=ET)) is False


def test_market_respects_early_close() -> None:
    assert is_us_market_open(datetime(2026, 11, 27, 12, 59, tzinfo=ET)) is True
    assert is_us_market_open(datetime(2026, 11, 27, 13, 0, tzinfo=ET)) is False
