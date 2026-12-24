"""Probe free primary sources without recording events, contacting models or sending alerts."""

import argparse
import json
import re
from calendar import timegm
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

import feedparser

HALTS = "https://www.nasdaqtrader.com/rss.aspx?feed=tradehalts"
# Feed, permitted article path, stable issuer identifier. A source proves only its own issuer.
RELEASES = {
    "AMD": (
        "https://ir.amd.com/news-events/press-releases/rss",
        "/news-events/press-releases/detail/",
        "sec-cik-0000002488",
    ),
    "NVDA": (
        "https://nvidianews.nvidia.com/cats/press_release.xml",
        "/news/",
        "sec-cik-0001045810",
    ),
    "TSLA": ("https://ir.tesla.com/rss.xml", "/", "sec-cik-0001318605"),
    "AAPL": ("https://www.apple.com/newsroom/rss-feed.rss", "/newsroom/", "sec-cik-0000320193"),
}


def check_halts(entries: list, now: datetime, symbols: set[str]) -> dict:
    events = set()
    for row in entries:
        ticker = row.get("ndaq_issuesymbol", "").strip()
        if row.get("ndaq_market") != "NASDAQ" or not row.get("ndaq_reasoncode"):
            continue
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,15}", ticker):
            continue
        # Nasdaq's pubDate can be local midnight. The event has its own Eastern timestamp.
        raw = f"{row.get('ndaq_haltdate')} {row.get('ndaq_halttime')}"
        try:
            stamp = datetime.strptime(raw, "%m/%d/%Y %H:%M:%S" + (".%f" if "." in raw else ""))
        except ValueError:
            continue
        eastern = stamp.replace(tzinfo=ZoneInfo("America/New_York"))
        if eastern.utcoffset() != eastern.replace(fold=1).utcoffset():
            continue
        if eastern <= now:
            events.add((ticker, eastern.astimezone(UTC)))
    newest = max((stamp for _, stamp in events), default=None)
    return {
        "nasdaq_events": len(events),
        "matched_symbols": len({ticker for ticker, _ in events} & symbols),
        "latest_utc": newest.isoformat() if newest else None,
    }


def check_releases(ticker: str, entries: list, now: datetime) -> dict:
    url, prefix, _ = RELEASES[ticker]
    links, dated, complete = set(), {}, set()
    for row in entries:
        try:
            link = urlsplit(row.get("link", ""))
        except ValueError:
            continue
        if (
            link.scheme != "https"
            or link.netloc != urlsplit(url).netloc
            or not link.path.startswith(prefix)
            or link.path == prefix
            or not row.get("title")
        ):
            continue
        links.add(link.path)
        # Atom updated is a revision time, not proof of publication.
        published = row.get("published_parsed")
        if not published:
            continue
        try:
            stamp = datetime.fromtimestamp(timegm(published), UTC)
        except (ValueError, TypeError, OverflowError, OSError):
            continue
        if stamp > now:
            continue
        dated[link.path] = stamp
        body = unescape(re.sub(r"<[^>]*>", " ", row.get("summary") or "")).strip()
        if body and body != row["title"].strip():
            complete.add(link.path)
    newest = max(dated.values(), default=None)
    return {
        "original_links": len(links),
        "dated": len(dated),
        "with_evidence": len(complete),
        "latest_utc": newest.isoformat() if newest else None,
    }


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def probe(members: list[dict]) -> dict:
    client = build_opener(_NoRedirect)
    symbols = {s for m in members for s in [m["ticker"], *m.get("aliases", [])]}
    identities = {(m["ticker"], m["issuer_id"]) for m in members}
    results = {}
    for key, url in {"halts": HALTS, **{t: r[0] for t, r in RELEASES.items()}}.items():
        request = Request(
            url, headers={"User-Agent": "news-agent/0.1 (market-research RSS reader)"}
        )
        try:
            with client.open(request, timeout=12) as response:
                if response.url != url:
                    raise ValueError("Unexpected redirect")
                data = response.read(4_000_001)
            if len(data) > 4_000_000:
                raise ValueError("Feed exceeds size limit")
            feed = feedparser.parse(data)
            if not feed.version or feed.bozo or (key != "halts" and not feed.entries):
                raise ValueError("Invalid feed")
            now = datetime.now(UTC)
            if key == "halts":
                if feed.feed.get("ndaq_numitems") != str(len(feed.entries)):
                    raise ValueError("Missing or truncated halt feed")
                result = check_halts(feed.entries, now, symbols)
                if not members:
                    del result["matched_symbols"]
            else:
                result = check_releases(key, feed.entries, now)
                if members:
                    result["candidate_match"] = (key, RELEASES[key][2]) in identities
            results[key] = {"rows": len(feed.entries), **result}
        except HTTPError as exc:
            results[key] = {"http_error": exc.code}
        except (OSError, ValueError) as exc:
            results[key] = {"error": type(exc).__name__}
    return {"scope": "public_sample_only", "sources": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, help="Optional private candidate JSON")
    args = parser.parse_args()
    rows = []
    if args.candidate:
        try:
            with args.candidate.open("rb") as handle:
                candidate = handle.read(10_000_001)
            if len(candidate) > 10_000_000:
                parser.error("Candidate exceeds 10 MB")
            rows = json.loads(candidate)["members"]
            if (
                not isinstance(rows, list)
                or not rows
                or not all(
                    isinstance(row, dict)
                    and isinstance(row.get("ticker"), str)
                    and isinstance(row.get("issuer_id"), str)
                    and isinstance(row.get("aliases", []), list)
                    and all(isinstance(s, str) for s in row.get("aliases", []))
                    for row in rows
                )
            ):
                parser.error("Expected issuer IDs, tickers and optional alias lists")
        except (OSError, KeyError, TypeError, ValueError):
            parser.error("Unreadable candidate file")
    print(json.dumps(probe(rows), indent=2))


if __name__ == "__main__":
    main()
