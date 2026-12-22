from types import SimpleNamespace

import pandas as pd
import pytest

from news_agent.markets.yahoo import YahooMarketDataProvider


@pytest.mark.parametrize(
    "fast_info,info,daily,intraday,price,change,trend",
    [
        pytest.param(
            {"last_price": 105.0, "previous_close": 100.0},
            {},
            list(range(1, 80)),
            [103.0, 104.0],
            105.0,
            5.0,
            "uptrend",
            id="fast-info-price",
        ),
        pytest.param(
            {}, {}, [10.0, 12.0], [], 12.0, 20.0, "insufficient data", id="daily-fallback"
        ),
        pytest.param(
            {},
            {},
            [95.0, 100.0, 105.0],
            [104.0, 106.0],
            106.0,
            6.0,
            "insufficient data",
            id="intraday-price-daily-previous-close",
        ),
        pytest.param(
            {"last_price": 105.0},
            {"regularMarketChangePercent": 4.25, "regularMarketPreviousClose": 100.0},
            [95.0, 100.0, 105.0],
            [104.0, 105.0],
            105.0,
            4.25,
            "insufficient data",
            id="quote-change-percent",
        ),
    ],
)
def test_yahoo_price_and_change_precedence(
    monkeypatch, fast_info, info, daily, intraday, price, change, trend
) -> None:
    ticker = SimpleNamespace(
        fast_info=fast_info,
        info=info,
        history=lambda period, interval: pd.DataFrame(
            {"Close": intraday if interval == "5m" else daily}
        ),
    )
    monkeypatch.setattr("news_agent.markets.yahoo.yf.Ticker", lambda symbol: ticker)

    snapshot = YahooMarketDataProvider().get_snapshot("aapl")

    assert snapshot.symbol == "AAPL"
    assert snapshot.price == price
    assert snapshot.percent_change == change
    assert snapshot.indicators["trend"] == trend
