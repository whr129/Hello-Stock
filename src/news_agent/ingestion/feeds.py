from calendar import timegm
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.request import Request, urlopen

import feedparser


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
    articles: list[FeedArticle] = []
    for entry in feed.entries:
        # Keep edits in raw_payload for capture. An update cannot establish publication.
        parsed = entry.get("published_parsed")
        try:
            published_at = datetime.fromtimestamp(timegm(parsed), UTC) if parsed else None
        except (ValueError, TypeError, OverflowError):
            published_at = None

        articles.append(
            FeedArticle(
                title=entry.get("title", "Untitled"),
                url=entry.get("link", ""),
                published_at=published_at,
                summary=entry.get("summary"),
                author=entry.get("author"),
                raw_payload=dict(entry),
            )
        )
    return [article for article in articles if article.url]
