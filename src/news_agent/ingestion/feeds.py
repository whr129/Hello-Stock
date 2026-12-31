import re
from calendar import timegm
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.request import Request, urlopen
from xml.etree import ElementTree

import feedparser

from news_agent.storage.models import Source

CENSUS_FEED = "https://www.census.gov/economic-indicators/indicator.xml"
H15_FEED = "https://www.federalreserve.gov/feeds/h15.xml"
BIS_FEEDS = frozenset(
    "https://www.bis.org/doclist/" + name + ".rss"
    for name in ("all_pressrels", "cbspeeches", "all_statistics")
)


def is_census_feed(source: Source) -> bool:
    return (
        getattr(source, "url", None) == CENSUS_FEED
        and source.provider == "rss"
        and source.owner_user_id is None
        and ((source.config or {}).get("feed_url") or source.external_account or source.url)
        == CENSUS_FEED
    )


def valid_indicator(url: str, key: object) -> bool:
    return (
        url.startswith("https://www.census.gov/")
        and isinstance(key, str)
        and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key) is not None
    )


def _announcement_dates(url: str, payload: bytes) -> dict[str, str]:
    if url != H15_FEED:
        return {}
    # Read the original element because feedparser merges dc:date and atom:updated.
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError:
        return {}
    rss = "{http://purl.org/rss/1.0/}"
    dc = "{http://purl.org/dc/elements/1.1/}"
    dates: dict[str, str] = {}
    ambiguous: set[str] = set()
    for item in root.findall(rss + "item"):
        link = item.findtext(rss + "link", "").strip()
        date = item.findtext(dc + "date", "").strip()
        if link in dates and dates[link] != date:
            ambiguous.add(link)
        dates[link] = date
    return {link: date for link, date in dates.items() if link not in ambiguous}


def _publication(url: str, entry: dict, announcement: str | None) -> datetime | None:
    raw = entry.get("published", "")
    parsed = entry.get("published_parsed")
    if parsed and isinstance(raw, str):
        try:
            stamp = datetime.fromtimestamp(timegm(parsed), UTC)
        except (ValueError, TypeError, OverflowError):
            return None
        if re.search(r"\d{2}:\d{2}", raw):
            return stamp if re.search(
                r"(?:Z|[+-]\d{2}:?\d{2}|UT|UTC|GMT|[ECMP][SD]T)\s*$", raw
            ) else None
        entry.update(publication_date=stamp.date().isoformat(),
                     publication_time_precision="date", publication_time_source="published")
    if announcement and url == H15_FEED:
        try:
            stamp = datetime.fromisoformat(announcement)
        except ValueError:
            return None
        if stamp.tzinfo is not None and re.search(r"T\d{2}:\d{2}", announcement):
            entry.update(published_raw=announcement, publication_time_precision="instant",
                         publication_time_source="dc:date")
            return stamp.astimezone(UTC)
    if url in BIS_FEEDS:
        try:
            date = datetime.strptime(entry.get("cb_publicationdate", ""), "%d %b %Y").date()
        except (ValueError, TypeError):
            return None
        entry.update(publication_date=date.isoformat(), publication_time_precision="date",
                     publication_time_source="cb:publicationDate")
    return None


@dataclass(frozen=True)
class FeedArticle:
    title: str
    url: str
    published_at: datetime | None
    summary: str | None
    author: str | None
    raw_payload: dict


def parse_feed(url: str, timeout_seconds: int = 15) -> list[FeedArticle]:
    request = Request(
        url,
        headers={
            "User-Agent": "news-agent/0.1 (market-research RSS reader)",
            "Accept": (
                "application/rss+xml, application/atom+xml, application/xml, "
                "text/xml;q=0.9, */*;q=0.8"
            ),
        },
    )
    with urlopen(request, timeout=timeout_seconds) as response:
        payload = response.read()

    feed = feedparser.parse(payload)
    if not feed.version or (feed.bozo and not feed.entries):
        raise ValueError("Invalid RSS or Atom feed")
    announcement_dates = _announcement_dates(url, payload)
    articles: list[FeedArticle] = []
    for entry in feed.entries:
        # Keep edits separately. Publisher calendar dates cannot establish urgency.
        raw = dict(entry)
        for field in ("publication_date", "publication_time_precision", "publication_time_source"):
            raw.pop(field, None)  # Only the reviewed parser can assign provenance.
        published_at = _publication(url, raw, announcement_dates.get(entry.get("link", "")))

        articles.append(
            FeedArticle(
                title=entry.get("title", "Untitled"),
                url=entry.get("link", ""),
                published_at=published_at,
                summary=entry.get("summary"),
                author=entry.get("author"),
                raw_payload=raw,
            )
        )
    return [article for article in articles if article.url]
