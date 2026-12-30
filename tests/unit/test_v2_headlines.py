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
