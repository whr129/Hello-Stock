from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace

import pytest

from news_agent.ingestion.feeds import BIS_FEEDS, H15_FEED, parse_feed
from news_agent.ingestion.providers import RSSIngestProvider
from news_agent.v2.capture import item_metadata


def rss_cb(date: str, *, extra: str = "", link: str = "https://example.com/news") -> bytes:
    return f"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
    xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:cb="http://www.cbwiki.net/wiki/index.php/Specification_1.1"
    xmlns:atom="http://www.w3.org/2005/Atom"><item>
    <title>Announcement</title><link>{link}</link><dc:date>{date}</dc:date>
    {extra}</item></rdf:RDF>""".encode()


def feed_item(monkeypatch, url, payload):
    monkeypatch.setattr("news_agent.ingestion.feeds.urlopen", lambda *a, **k: BytesIO(payload))
    source = SimpleNamespace(
        id=1, provider="rss", external_account=url, config={}, field_mapping={}
    )
    return RSSIngestProvider().fetch_items(source, timeout_seconds=5)[0]


def test_h15_recovers_original_dc_date_even_with_a_separate_update(monkeypatch):
    item = feed_item(monkeypatch, H15_FEED, rss_cb(
        "2026-11-12T17:07:00-05:00",
        extra="<atom:updated>2026-11-13T12:00:00Z</atom:updated>",
    ))
    assert item.published_at == datetime(2026, 11, 12, 22, 7, tzinfo=UTC)
    metadata = item_metadata(item)
    assert metadata["publication_time_source"] == "dc:date"
    assert metadata["publication_time_precision"] == "instant"
    assert metadata["published_raw"] == "2026-11-12T17:07:00-05:00"
    assert metadata["updated_parsed"] == "2026-11-13T12:00:00+00:00"


@pytest.mark.parametrize("date", ["2026-11-12", "2026-11-12T17:07:00", "invalid"])
def test_h15_requires_an_explicit_time_and_timezone(monkeypatch, date):
    item = feed_item(monkeypatch, H15_FEED, rss_cb(date))
    assert item.published_at is None


@pytest.mark.parametrize("url", sorted(BIS_FEEDS))
def test_bis_preserves_calendar_date_without_inventing_midnight(monkeypatch, url):
    item = feed_item(monkeypatch, url, rss_cb(
        "2026-12-18T00:00:00Z", extra="<cb:publicationDate>18 Dec 2026</cb:publicationDate>"
    ))
    assert item.published_at is None
    metadata = item_metadata(item)
    assert metadata["publication_date"] == "2026-12-18"
    assert metadata["publication_time_precision"] == "date"
    assert metadata["publication_time_source"] == "cb:publicationDate"


def test_generic_dc_date_never_becomes_a_publication_time(monkeypatch):
    item = feed_item(monkeypatch, "https://example.com/feed", rss_cb("2026-11-12T17:07:00Z"))
    assert item.published_at is None
    assert "publication_time_source" not in item_metadata(item)


@pytest.mark.parametrize("date", ["2026-11-12", "2026-11-12T17:07:00"])
def test_generic_published_date_does_not_guess_a_time_or_timezone(monkeypatch, date):
    payload = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>Announcement</title><link href="https://example.com/news"/>
      <published>{date}</published></entry></feed>""".encode()
    item = feed_item(monkeypatch, "https://example.com/feed", payload)
    assert item.published_at is None


def test_h15_atom_update_cannot_replace_a_missing_dc_date(monkeypatch):
    payload = rss_cb("", extra=(
        "<atom:updated>2026-11-13T12:00:00Z</atom:updated>"
        "<publication_time_source>dc:date</publication_time_source>"
    ))
    item = feed_item(monkeypatch, H15_FEED, payload)
    assert item.published_at is None
    assert "publication_time_source" not in item_metadata(item)


def test_h15_rejects_conflicting_publication_dates_for_the_same_link(monkeypatch):
    payload = rss_cb("2026-11-12T17:07:00Z").replace(
        b"</rdf:RDF>",
        b"<item><title>Conflict</title><link>https://example.com/news</link>"
        b"<dc:date>2026-11-13T17:07:00Z</dc:date></item></rdf:RDF>",
    )
    monkeypatch.setattr("news_agent.ingestion.feeds.urlopen", lambda *a, **k: BytesIO(payload))
    assert all(item.published_at is None for item in parse_feed(H15_FEED))


def test_plain_feed_request_and_publication_time(monkeypatch):
    payload = b"""<rss><channel><item><title>News</title><link>https://example.com/a</link>
    <pubDate>Fri, 18 Dec 2026 16:00:00 GMT</pubDate></item></channel></rss>"""

    def fetch(request, timeout):
        assert request.get_header("User-agent") == "news-agent/0.1 (market-research RSS reader)"
        assert "application/rss+xml" in request.get_header("Accept")
        assert timeout == 7
        return BytesIO(payload)

    monkeypatch.setattr("news_agent.ingestion.feeds.urlopen", fetch)
    item, = parse_feed("https://example.com/feed", timeout_seconds=7)
    assert item.title == "News"
    assert item.published_at == datetime(2026, 12, 18, 16, tzinfo=UTC)


@pytest.mark.parametrize("payload", [b"<html><body>Access denied</body></html>", b"<rss><channel>"])
def test_http_200_error_pages_and_broken_empty_feeds_are_failures(monkeypatch, payload):
    monkeypatch.setattr("news_agent.ingestion.feeds.urlopen", lambda *a, **k: BytesIO(payload))
    with pytest.raises(ValueError, match="Invalid RSS or Atom"):
        parse_feed("https://example.com/feed")


def test_valid_empty_feed_is_successful(monkeypatch):
    payload = b'<feed xmlns="http://www.w3.org/2005/Atom"><title>Empty feed</title></feed>'
    monkeypatch.setattr("news_agent.ingestion.feeds.urlopen", lambda *a, **k: BytesIO(payload))
    assert parse_feed("https://example.com/feed") == []
