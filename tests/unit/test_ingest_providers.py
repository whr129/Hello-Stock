from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from news_agent.ingestion.feeds import FeedArticle
from news_agent.ingestion.providers import (
    AccountFeedProvider,
    AlphaVantageNewsProvider,
    FinnhubNewsProvider,
    PolygonNewsProvider,
    RSSIngestProvider,
)


def test_rss_provider_maps_feed_items(monkeypatch) -> None:
    article = FeedArticle(
        title="Example",
        url="https://example.com",
        published_at=datetime(2026, 5, 29, tzinfo=UTC),
        summary="Summary",
        author="Author",
        raw_payload={"headline": "", "body": None, "writer": 123},
    )
    parse = Mock(return_value=[article])
    monkeypatch.setattr("news_agent.ingestion.providers.parse_feed", parse)
    source = SimpleNamespace(
        id=1,
        provider="rss",
        external_account="https://feed.example/rss",
        url="https://feed.example/rss",
        config={"feed_url": "https://feed.example/rss"},
        field_mapping={"title_field": "headline", "body_field": "body", "author_field": "writer"},
    )

    items = RSSIngestProvider().fetch_items(source, timeout_seconds=5)

    assert len(items) == 1
    assert items[0].title == "Example"
    assert items[0].body_text == "Summary"
    assert items[0].author == "123"
    assert items[0].url == article.url
    assert items[0].raw_payload == article.raw_payload
    assert items[0].metadata == {"source_id": 1}
    assert items[0].published_at == article.published_at
    assert items[0].provider == "rss"
    parse.assert_called_once_with("https://feed.example/rss", timeout_seconds=5)
    assert items[0].external_id == "https://example.com"
    assert items[0].account == "https://feed.example/rss"


def test_account_feed_provider_uses_field_mapping(monkeypatch) -> None:
    article = FeedArticle(
        title="Ignored",
        url="https://example.com/post",
        published_at=None,
        summary=None,
        author=None,
        raw_payload={
            "headline": "Mapped",
            "body": "Mapped body",
            "link": "https://example.com/mapped",
            "writer": "Mapped author",
            "identifier": 42,
        },
    )
    monkeypatch.setattr("news_agent.ingestion.providers.parse_feed", Mock(return_value=[article]))
    source = SimpleNamespace(
        id=2,
        provider="twitter",
        external_account="@openai",
        url="twitter://@openai",
        config={"feed_url": "https://feed.example/twitter/openai"},
        field_mapping={
            "title_field": "headline",
            "body_field": "body",
            "url_field": "link",
            "external_id_field": "identifier",
            "author_field": "writer",
        },
    )

    items = AccountFeedProvider("twitter").fetch_items(source, timeout_seconds=5)

    assert items[0].title == "Mapped"
    assert items[0].body_text == "Mapped body"
    assert items[0].author == "Mapped author"
    assert items[0].url == "https://example.com/mapped"
    assert items[0].external_id == "42"
    assert items[0].provider == "twitter"
    assert items[0].account == "@openai"
    assert items[0].raw_payload == article.raw_payload
    assert items[0].metadata == {"source_id": 2}
    assert items[0].published_at == article.published_at


def test_twitter_provider_requires_feed_url() -> None:
    source = SimpleNamespace(
        id=2,
        provider="twitter",
        external_account="@openai",
        url="twitter://@openai",
        config={},
        field_mapping={},
    )

    with pytest.raises(ValueError, match="twitter source requires config.feed_url"):
        AccountFeedProvider("twitter").fetch_items(source, timeout_seconds=5)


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
