from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from news_agent.ingestion.cleaning import (
    canonical_article_url,
)
from news_agent.ingestion.feeds import FeedArticle
from news_agent.ingestion.providers import RSSIngestProvider

NOW = datetime(2026, 1, 2, tzinfo=UTC)


def article(**changes):
    return FeedArticle(
        **{
            "url": "https://example.com/story",
            "title": "Company raises earnings guidance",
            "summary": "The outlook is $4.50 a share.",
            "published_at": NOW,
            "author": None,
            "raw_payload": {},
            **changes,
        }
    )


def fetch(monkeypatch, rows, config=None, *, url="https://example.com/feed"):
    monkeypatch.setattr("news_agent.ingestion.providers.parse_feed", lambda *a, **k: rows)
    source = SimpleNamespace(
        id=1,
        owner_user_id=None,
        provider="rss",
        url=url,
        external_account="",
        config=config or {},
        field_mapping={},
    )
    return RSSIngestProvider().fetch_items(source, 5)


def test_canonical_url_preserves_content_query_and_rejects_unsafe_inputs():
    assert (
        canonical_article_url(
            " HTTPS://Example.COM:443/story?id=2&ref=release&source=wire&x=a%2Fb&utm_source=x#top "
        )
        == "https://example.com/story?id=2&ref=release&source=wire&x=a%2Fb"
    )
    for url in (
        "javascript:alert(1)",
        "https://u:p@example.com/a",
        "https://@example.com/a",
        "https://127.0.0.1/a",
        "https://example.com:bad/a",
        "https://example.com/a\x00",
        "https://examp\nle.com/a",
        "https://example.com/a\\b",
        "https://example.com/%00a",
        "https://example.com/a\n",
        "https://example.com:0/a",
    ):
        assert canonical_article_url(url) == "", url


def test_conflicting_ties_hold_one_identity_and_keep_unrelated_news(monkeypatch):
    first, second = article(), article(summary="The outlook is $7.00 a share.")
    good = article(url="https://example.com/another", title="Another company reports earnings")
    items = fetch(monkeypatch, [first, good, second])
    assert [item.url for item in items] == [good.url]
    assert items.cleaning_conflicts == 1
    with pytest.raises(ValueError, match="Conflicting feed entries"):
        fetch(monkeypatch, [first, second])
