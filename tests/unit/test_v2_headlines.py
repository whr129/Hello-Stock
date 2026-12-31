from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from news_agent.storage.models import Source
from news_agent.v2 import headlines
from news_agent.v2.registry import Registry


def member(ticker="TEST", issuer="issuer-1"):
    return {
        "issuer_id": issuer,
        "ticker": ticker,
        "name": "Test Corporation",
        "aliases": [],
        "news_names": ["Test Corp"],
    }


@pytest.mark.parametrize(
    "change",
    [
        {"members": []},
        {"members": [{"ticker": f"T{i}", "issuer_id": str(i), "name": str(i)} for i in range(150)]},
        {"members": [member(), member("OTHER")]},
        {"members": [member(), member("OTHER", "issuer-2")]},
        {"members": [member() | {"aliases": ["TEST"]}]},
        {"members": [member() | {"unexpected": "ignored"}]},
        {"members": [member() | {"news_names": [" "]}]},
    ],
)
def test_scope_rejects_ambiguous_or_unbounded_inputs(change):
    with pytest.raises(ValueError):
        Registry.model_validate(change)


def test_scope_and_source_require_explicit_ownership():
    assert len(Registry.model_validate({"members": [member()]}).members) == 1
    source = Source(
        url=headlines.GAL,
        external_account=headlines.GAL,
        provider="gdelt_gal",
        enabled=True,
        owner_user_id=None,
        config=dict(headlines.CONFIG),
    )
    assert headlines.valid_source(source)
    source.enabled = False
    assert not headlines.valid_source(source)
    source.enabled = True
    source.config = source.config | {"alert_enabled": True}
    assert not headlines.valid_source(source)


def test_fetch_checks_feed_shape_and_timezone(monkeypatch):
    monkeypatch.setattr(headlines, "_fetch", lambda *args: b"feed")
    feed = SimpleNamespace(
        bozo=False,
        version="rss20",
        entries=[{}],
        feed={"updated": "Thu, 24 Dec 2026 10:00:00 +0000"},
    )
    monkeypatch.setattr(headlines.feedparser, "parse", lambda _: feed)
    assert headlines.fetch_headlines()[0] == datetime(2026, 12, 24, 10, tzinfo=UTC)
    feed.feed["updated"] = "Thu, 24 Dec 2026 10:00:00"
    with pytest.raises(ValueError):
        headlines.fetch_headlines()
    feed.bozo = True
    with pytest.raises(ValueError):
        headlines.fetch_headlines()


@pytest.mark.parametrize("reverse", [False, True])
def test_headline_duplicates_preserve_query_identity_and_hold_conflicts(reverse):
    rows = [
        {"title": "Test Corp reports results", "link": "https://example.com/story?id=1&utm_source=a"},
        {"title": "Test Corp reports results", "link": "https://example.com/story?id=1#top"},
        {"title": "Unrelated issuer raises guidance", "link": "https://example.com/unrelated"},
        {"title": "Unrelated issuer cuts guidance", "link": "https://example.com/unrelated"},
        {"title": "Test Corp raises guidance", "link": "https://example.com/story?id=2"},
        {"title": "Test Corp withdraws guidance", "link": "https://example.com/story?id=2"},
        {"title": "<b>Test Corp</b> announces a product", "link": "https://example.com/story?id=3"},
    ]
    if reverse:
        rows.reverse()
    cleaned, duplicates, conflicts = headlines.clean_headlines(rows, [member()])
    assert sorted((r["title"], r["link"]) for r in cleaned) == [
        ("Test Corp announces a product", "https://example.com/story?id=3"),
        ("Test Corp reports results", "https://example.com/story?id=1"),
    ]
    assert duplicates == 1 and conflicts == 1


def test_headline_cleaning_does_not_trust_embedded_clock_or_invalid_links():
    rows = [
        {"title": "Test Corp raises guidance", "link": "https://example.com/a",
         "published": "2026-12-24T10:00:00Z"},
        {"title": "Test Corp withdraws guidance", "link": "https://example.com/a",
         "published": "2026-12-24T10:01:00Z"},
        *({"title": "Test Corp results", "link": url} for url in (
            "http://example.com/b",
            "https://example.com:81/b",
            "https://user:password@example.com/b",
            "https://example.com\\@evil.example/b",
            "https://127.0.0.1/b",
        )),
    ]
    cleaned, duplicates, conflicts = headlines.clean_headlines(rows, [member()])
    assert not cleaned and duplicates == 0 and conflicts == 1
