"""Explicitly collect nine dated company RSS feeds into V2 evidence only."""

import argparse
import asyncio
import json
import re
from calendar import timegm
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.request import build_opener

import feedparser
from sqlalchemy import select

from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Source
from news_agent.v2.capture import _lock, capture_item, mark_captured
from news_agent.v2.pilot_sources import (
    ISSUER_FEEDS,
    ISSUER_FRESHNESS,
    PRESS_ROOMS,
    _fetch,
    _NoRedirect,
    _ReleasePage,
    issuer_release_url,
    issuer_source_ticker,
)


class _VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        if tag in {"p", "div", "br"}:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_text(value: str) -> str:
    parser = _VisibleText()
    parser.feed(value[:32_000])
    parser.close()
    return re.sub(r"\s+", " ", "".join(parser.parts)).strip()[:8000]


def release_entry(ticker: str, entry: dict, now: datetime) -> dict | None:
    """Reject unknown publication dates and any link outside the issuer's release paths."""
    link = entry.get("link", "")
    if not isinstance(link, str) or not issuer_release_url(ticker, link):
        return None
    title = clean_text(str(entry.get("title", "")))[:512]
    if not title:
        return None
    # Feedparser also parses date-only values and silently assumes midnight.
    if not re.search(
        r"\d{2}:\d{2}(?::\d{2})?\s*(?:UTC|GMT|Z|[+-]\d{2}:?\d{2})$",
        str(entry.get("published", "")).strip(),
    ):
        return None
    try:
        published = datetime.fromtimestamp(timegm(entry["published_parsed"]), UTC)
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return None
    if published > now:
        return None
    body = clean_text(str(entry.get("summary", "")))
    if body == title:
        body = ""
    return {"url": link, "title": title, "text": body, "published_at": published}


def fetch_releases(ticker: str, *, limit: int, now: datetime) -> dict:
    """Fetch bounded public text without following redirects or untrusted feed targets."""
    client = build_opener(_NoRedirect)
    data = feedparser.parse(_fetch(client, ISSUER_FEEDS[ticker][0], 4_000_000))
    if data.bozo or not data.version or not data.entries:
        raise ValueError("Invalid or empty RSS feed")
    items, seen = [], set()
    sampled_pages = 0
    page_errors = 0
    for entry in data.entries[:200]:
        item = release_entry(ticker, entry, now)
        if item is None or item["url"] in seen:
            continue
        seen.add(item["url"])
        if len(item["text"]) < 30 and ticker in PRESS_ROOMS:
            if sampled_pages >= limit:
                continue
            sampled_pages += 1
            try:
                page = _ReleasePage(item["title"])
                page.feed(_fetch(client, item["url"], 2_500_000).decode("utf-8", "replace"))
                page.close()
                for value in (page.paragraph, page.description):
                    body = clean_text(value)
                    if len(body) >= 30 and body != item["title"]:
                        item["text"] = body
                        break
            except (OSError, ValueError):
                page_errors += 1
                continue
        if len(item["text"]) < 30:
            continue
        items.append(item)
        if len(items) >= limit:
            break
    return {"items": items, "sampled_pages": sampled_pages, "page_errors": page_errors}


async def issuer_source(session, ticker: str) -> Source:
    feed, _, issuer_id = ISSUER_FEEDS[ticker]
    await _lock(session, "issuer-feed:" + ticker)
    source = await session.scalar(select(Source).where(Source.url == feed))
    if source is not None:
        if issuer_source_ticker(source) != ticker:
            raise ValueError("Existing source is not owned by the issuer collector")
        return source
    source = Source(
        name=f"{ticker} company releases",
        url=feed,
        external_account=feed,
        provider="issuer_rss",
        category="markets",
        fetch_mode="manual",
        enabled=True,
        trust_score=1.0,
        config={
            "research_enabled": True,
            "research_review_kind": "issuer_release",
            "issuer_ticker": ticker,
            "issuer_id": issuer_id,
            "pipeline_tier": "v2_issuer",
            "alert_enabled": False,
        },
    )
    session.add(source)
    await session.flush()
    return source


async def collect_issuer_feeds(
    session, *, tickers: list[str] | None = None, limit: int = 10, now: datetime | None = None
) -> dict:
    """Record immutable evidence; no scoring, embeddings, legacy articles or delivery."""
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    selected = list(dict.fromkeys(tickers if tickers is not None else ISSUER_FEEDS))
    if not selected or any(ticker not in ISSUER_FEEDS for ticker in selected):
        raise ValueError("Only fixed dated issuer feeds are supported")
    if now is not None and (now.tzinfo is None or now.utcoffset() is None):
        raise ValueError("now must be timezone-aware")
    result = {}
    for ticker in selected:
        source = None
        try:
            async with session.begin_nested():
                source = await issuer_source(session, ticker)
            batch = await asyncio.to_thread(
                fetch_releases, ticker, limit=limit, now=now or datetime.now(UTC)
            )
            observed = now or datetime.now(UTC)
            async with session.begin_nested():
                for item in batch["items"]:
                    await capture_item(
                        session,
                        source,
                        **item,
                        observed_at=observed,
                        historical=item["published_at"] < observed - ISSUER_FRESHNESS,
                        metadata={
                            "issuer_id": ISSUER_FEEDS[ticker][2],
                            "issuer_ticker": ticker,
                            "provider_key": item["url"],
                            "release_id": item["url"],
                            "event_type": "issuer_release",
                        },
                    )
                if batch["items"]:
                    await mark_captured(session, source.id)
                    source.last_success_at = observed
                source.last_fetched_at = observed
                source.last_error = (
                    "Partial original-page failures"
                    if batch["page_errors"]
                    else None
                    if batch["items"]
                    else "No dated release evidence"
                )
            result[ticker] = {
                "observations_processed": len(batch["items"]),
                "sampled_pages": batch["sampled_pages"],
                "page_errors": batch["page_errors"],
            }
        except (OSError, ValueError) as exc:
            # Only a class name is reported; remote error bodies and URLs are untrusted.
            if source is not None:
                source.last_fetched_at = now or datetime.now(UTC)
                source.last_error = type(exc).__name__
            result[ticker] = {"error": type(exc).__name__}
    return result


async def _main(args):
    if not args.apply:
        print(json.dumps({t: ISSUER_FEEDS[t][0] for t in args.ticker or ISSUER_FEEDS}, indent=2))
        return
    factory = create_session_factory()
    try:
        async with factory.begin() as session:
            result = await collect_issuer_feeds(session, tickers=args.ticker, limit=args.limit)
        print(json.dumps(result, indent=2))
    finally:
        await factory.kw["bind"].dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Fetch public feeds and record evidence"
    )
    parser.add_argument("--ticker", choices=sorted(ISSUER_FEEDS), action="append")
    parser.add_argument("--limit", type=int, default=10)
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
