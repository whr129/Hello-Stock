from datetime import UTC, datetime
from types import SimpleNamespace

from news_agent.ingestion.providers import (
    AlphaVantageNewsProvider,
    FinnhubNewsProvider,
    PolygonNewsProvider,
)


def test_alpha_vantage_provider_maps_news_sentiment(monkeypatch) -> None:
    monkeypatch.setattr(
        "news_agent.ingestion.providers._fetch_json",
        lambda url, timeout_seconds: {
            "feed": [
                {
                    "title": "NVDA expands AI capacity",
                    "url": "https://example.com/nvda",
                    "summary": "Semiconductor demand improved.",
                    "time_published": "20260529T143000",
                    "source": "Example Wire",
                }
            ]
        },
    )
    source = SimpleNamespace(
        id=3,
        provider="alpha_vantage",
        external_account="NEWS_SENTIMENT",
        config={"api_key": "test", "tickers": ["NVDA"], "topics": ["technology"]},
    )

    items = AlphaVantageNewsProvider().fetch_items(source, timeout_seconds=5)

    assert len(items) == 1
    assert items[0].title == "NVDA expands AI capacity"
    assert items[0].provider == "alpha_vantage"


def test_finnhub_keeps_articles_with_invalid_or_missing_timestamps(monkeypatch) -> None:
    monkeypatch.setattr(
        "news_agent.ingestion.providers._fetch_json",
        lambda url, timeout_seconds: [
            {
                "id": 42,
                "headline": "Fed decision moves markets",
                "url": "https://example.com/fed",
                "summary": "Treasury yields moved.",
                "datetime": 1780055400,
                "source": "Example Wire",
            },
            {"url": "https://example.com/late", "datetime": "unknown"},
            {"url": "https://example.com/undated"},
        ],
    )
    source = SimpleNamespace(
        id=4,
        provider="finnhub",
        external_account="market-news",
        config={"api_key": "test", "category": "general"},
    )

    items = FinnhubNewsProvider().fetch_items(source, timeout_seconds=5)

    dated, invalid, undated = items
    assert dated.published_at == datetime(2026, 5, 29, 11, 50, tzinfo=UTC)
    assert invalid.published_at is undated.published_at is None
    assert dated.external_id == "42"
    assert dated.title == "Fed decision moves markets"


def test_polygon_provider_maps_ticker_news(monkeypatch) -> None:
    monkeypatch.setattr(
        "news_agent.ingestion.providers._fetch_json",
        lambda url, timeout_seconds: {
            "results": [
                {
                    "id": "abc",
                    "title": "Cloud capex lifts suppliers",
                    "article_url": "https://example.com/cloud",
                    "description": "AI infrastructure spending rose.",
                    "published_utc": "2026-05-29T14:30:00Z",
                    "publisher": {"name": "Example Wire"},
                    "tickers": ["NVDA", "AVGO"],
                }
            ]
        },
    )
    source = SimpleNamespace(
        id=5,
        provider="polygon",
        external_account="NVDA",
        config={"api_key": "test", "ticker": "NVDA"},
    )

    items = PolygonNewsProvider().fetch_items(source, timeout_seconds=5)

    assert len(items) == 1
    assert items[0].external_id == "abc"
    assert items[0].metadata["tickers"] == ["NVDA", "AVGO"]
