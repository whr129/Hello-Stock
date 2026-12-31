from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from news_agent.v2 import headlines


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
