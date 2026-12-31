"""Probe free public sources without recording events, contacting models or sending alerts."""

import argparse
import json
import re
from calendar import timegm
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

import feedparser

HALTS = "https://www.nasdaqtrader.com/rss.aspx?feed=tradehalts"
GAL_TERMS = "https://gdeltproject.org/about.html"
GAL = "https://data.gdeltproject.org/gdeltv3/gal/feed.rss"
# Extending the collection catalog must not expand paid alert assessment.
ALERT_ISSUERS = frozenset({"AMD", "INTC", "INTU", "KLAC", "MCHP", "MRVL", "TER", "NVDA", "TSLA"})
# These IR sites publish the same RSS format with a separate page per release.
PRESS_ROOMS = {
    "AMD": ("ir.amd.com", "0000002488"),
    "INTC": ("www.intc.com", "0000050863"),
    "INTU": ("investors.intuit.com", "0000896878"),
    "KLAC": ("ir.kla.com", "0000319201"),
    "MCHP": ("ir.microchip.com", "0000827054"),
    "MRVL": ("investor.marvell.com", "0001835632"),
    "TER": ("investors.teradyne.com", "0000097210"),
    "EQIX": ("investor.equinix.com", "0001101239"),
    "IDXX": ("ir.idexx.com", "0000874716"),
    "ODFL": ("ir.odfl.com", "0000878927"),
    "PAYX": ("investor.paychex.com", "0000723531"),
}
NEWSROOMS = {"AXON", "INSM", "SNPS", "WDAY"}
PAGE_FEEDS = PRESS_ROOMS.keys() | NEWSROOMS | {"CSCO"}
# Feed, permitted article path, stable issuer identifier. A source proves only its own issuer.
RELEASES = {
    ticker: (
        f"https://{host}/news-events/press-releases/rss",
        "/news-events/press-releases/detail/",
        f"sec-cik-{cik}",
    )
    for ticker, (host, cik) in PRESS_ROOMS.items()
} | {
    "NVDA": (
        "https://nvidianews.nvidia.com/cats/press_release.xml",
        "/news/",
        "sec-cik-0001045810",
    ),
    "TSLA": ("https://ir.tesla.com/rss.xml", "/", "sec-cik-0001318605"),
    "AXON": (
        "https://investor.axon.com/press-releases?pagetemplate=rss", "/", "sec-cik-0001069183",
    ),
    "CSCO": (
        "https://newsroom.cisco.com/c/services/i/servlets/newsroom/rssfeed.json?feed=press-releases",
        "/c/r/newsroom/en/us/a/", "sec-cik-0000858877",
    ),
    "CSX": (
        "https://csx.com/media/press-releases.rss", "/media/press-releases/", "sec-cik-0000277948",
    ),
    "INSM": ("https://investor.insmed.com/releases?pagetemplate=rss", "/", "sec-cik-0001104506"),
    "MSFT": (
        "https://news.microsoft.com/source/tag/press-releases/feed/",
        "/source/", "sec-cik-0000789019",
    ),
    "SNPS": ("https://news.synopsys.com/home?pagetemplate=rss", "/", "sec-cik-0000883241"),
    "WDAY": (
        "https://newsroom.workday.com/press-releases?pagetemplate=rss",
        "/", "sec-cik-0001327811",
    ),
    "AAPL": ("https://www.apple.com/newsroom/rss-feed.rss", "/newsroom/", "sec-cik-0000320193"),
}


ISSUER_FRESHNESS = timedelta(hours=72)
# Apple publishes update-only entries; those cannot establish original publication time.
ISSUER_FEEDS = {ticker: value for ticker, value in RELEASES.items() if ticker != "AAPL"}


def roster_feeds(members) -> dict[str, str]:
    """A ticker alone cannot identify a feed after a listing or ownership change."""
    return {
        ticker: member.issuer_id
        for member in members
        for ticker in (member.ticker, *member.aliases)
        if ticker in ISSUER_FEEDS and ISSUER_FEEDS[ticker][2] == member.issuer_id
    }


def issuer_source_ticker(source) -> str | None:
    """Recognize only the dedicated collector's fixed, public issuer sources."""
    config = source.config or {}
    ticker = config.get("issuer_ticker")
    if not isinstance(ticker, str) or ticker not in ISSUER_FEEDS:
        return None
    feed, _, issuer_id = ISSUER_FEEDS[ticker]
    if (
        source.provider != "issuer_rss"
        or source.owner_user_id is not None
        or not source.enabled
        or source.url != feed
        or source.external_account != feed
        or config.get("feed_url", feed) != feed
        or config.get("issuer_id") != issuer_id
        or config.get("research_review_kind") != "issuer_release"
        or config.get("research_enabled") is not True
        or config.get("pipeline_tier") != "v2_issuer"
        or config.get("alert_enabled") is not False
    ):
        return None
    return ticker


def issuer_release_url(ticker: str, value: str) -> bool:
    """Allow only canonical original release paths, without redirects or tracking URLs."""
    if not value.isascii() or any(c.isspace() for c in value) or "?" in value or "#" in value:
        return False
    try:
        link = urlsplit(value)
    except ValueError:
        return False
    feed, prefix, _ = ISSUER_FEEDS[ticker]
    if (
        link.scheme != "https" or link.netloc != urlsplit(feed).netloc
        or link.query or link.fragment
    ):
        return False
    if ticker in PRESS_ROOMS:
        suffix = r"[0-9]+/[a-zA-Z0-9-]+/?"
    elif ticker in NEWSROOMS:
        suffix = r"20[0-9]{2}-[0-9]{2}-[0-9]{2}-[a-zA-Z0-9,-]+"
    else:
        suffix = {
            "CSCO": r"y20[0-9]{2}/m(?:0[1-9]|1[0-2])/[a-z0-9-]+\.html",
            "CSX": r"[a-z0-9-]+",
            "NVDA": r"[a-zA-Z0-9-]+/?",
            "TSLA": r"press-release/[a-zA-Z0-9-]+/?",
            "MSFT": r"20[0-9]{2}/[0-9]{2}/[0-9]{2}/[a-z0-9-]+/",
        }[ticker]
    return re.fullmatch(re.escape(prefix) + suffix, link.path) is not None


def release_link(ticker: str, entry: dict) -> str:
    link = entry.get("link")
    if not isinstance(link, str):
        return ""
    if ticker == "CSCO":
        return link.removesuffix("?source=rss")
    return link


def release_text(ticker: str, entry: dict) -> str:
    if ticker == "MSFT":
        # The WordPress summary only links back to the post.
        blocks = entry.get("content")
        if not isinstance(blocks, list) or len(blocks) != 1:
            return ""
        block = blocks[0]
        if not isinstance(block, dict) or block.get("type") != "text/html":
            return ""
        value = block.get("value")
    else:
        value = entry.get("summary")
    if not isinstance(value, str):
        return ""
    return value.partition("<b>More RSS Feeds:")[0] if ticker == "CSCO" else value


def tesla_non_release(entry: dict) -> bool:
    """Recognize reviewed IR calendar/shareholder entries without fetching their URLs."""
    value = entry.get("link")
    origin = "https://ir.tesla.com"
    if not isinstance(value, str) or len(value) > 2048 or not value.startswith(origin + "/"):
        return False
    path = value[len(origin):]
    if path == "/voluntary-retail-voting-program":
        return True
    if re.fullmatch(r"/webcast-20[0-9]{2}-[0-9]{2}-[0-9]{2}", path):
        try:
            datetime.strptime(path, "/webcast-%Y-%m-%d")
        except ValueError:
            return False
        return True
    if not re.fullmatch(r"/node/[0-9]+", path):
        return False
    title = entry.get("title")
    if not isinstance(title, str) or len(title) > 512:
        return False
    title = " ".join(unescape(title).split())
    if re.fullmatch(
        r"Tesla, Inc\. Q[1-4] 20[0-9]{2} Financial Results and Q&A Webcast", title, re.I
    ):
        return True
    summary = entry.get("summary")
    if (
        not re.fullmatch(r"Q[1-4] 20[0-9]{2}", title)
        or not isinstance(summary, str) or len(summary) > 32_000
    ):
        return False
    # Before results are posted, Tesla publishes just a quarterly calendar card.
    quarter, year = title.split()
    calendar = re.fullmatch(
        r'<div class="node node--type-quarterly-update node--view-mode-rss ds-1col clearfix"> '
        rf'{title} <div class="field-label-inline">Year</div> {year} '
        rf'<div class="field-label-inline">Quarter</div> {quarter} '
        r'<div class="field-label-inline">Earnings date</div> '
        r'<time datetime="(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)">([^<]+)</time> </div>',
        " ".join(summary.split()),
    )
    if calendar:
        try:
            day = datetime.fromisoformat(calendar[1])
        except ValueError:
            return False
        return calendar[2] == f"{day:%b} {day.day}, {day.year}"
    summary = " ".join(re.sub(r"<[^>]*>", " ", unescape(summary)).split()).casefold()
    return all(
        re.search(r"\b" + label + r"\b", summary)
        for label in (
            "earnings date", "press release reference", "event reference", "shareholder letter"
        )
    )


def company_term(pattern: str) -> str:
    # Latin names can adjoin Han, kana or Hangul particles without a space.
    boundary = r"[^\W\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]"
    return rf"(?<!{boundary})(?:{pattern})(?!{boundary})"


def matched_headlines(
    entries: Iterable[dict], members: list[dict]
) -> Iterator[tuple[str, str, list[str]]]:
    """Yield possible mentions only. Neither the headline nor its link proves attribution."""
    if len({row["issuer_id"] for row in members}) != len(members):
        raise ValueError("Duplicate candidate issuer")
    symbols = {}
    names: dict[str, set[str]] = {}
    for row in members:
        ticker = row["ticker"]
        for symbol in [ticker, *row.get("aliases", [])]:
            if symbol in symbols:
                raise ValueError("Ambiguous candidate symbol")
            symbols[symbol] = ticker
        for name in [row.get("name", ""), *row.get("news_names", [])]:
            if name.strip():
                names.setdefault(name.casefold().strip(), set()).add(ticker)
    terms = [re.escape(k) for k, owners in names.items() if len(owners) == 1]
    pattern = re.compile(company_term("|".join(terms))) if terms else None
    marked = re.compile(company_term(r"(?:\$|NASDAQ:\s*)([A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*)"))
    for entry in entries:
        title, url = entry.get("title"), entry.get("link")
        if not isinstance(title, str) or not isinstance(url, str) or len(url) > 2048:
            continue
        title = " ".join(title[:512].split())
        try:
            link = urlsplit(url)
            if link.scheme != "https" or not link.hostname or link.port not in (None, 443):
                continue
        except ValueError:
            continue
        if "@" in link.netloc or len(link.hostname) > 255 or "\\" in url:
            continue
        found = {symbols[key] for key in marked.findall(title) if key in symbols}
        if pattern:
            for match in pattern.finditer(title.casefold()):
                found.update(names[match.group()])
        if found:
            yield title, link._replace(fragment="").geturl(), sorted(found)


def check_headlines(entries: Iterable[dict], members: list[dict]) -> dict:
    """Count possible mentions only. GAL times can be discovery times, not publication."""
    hits: dict[str, set[str]] = {}
    for _, url, tickers in matched_headlines(entries, members):
        for ticker in tickers:
            hits.setdefault(ticker, set()).add(url)
    return {
        "discovery_only": True,
        "issuers_checked": len(members),
        "issuers_mentioned": len(hits),
        "links_per_ticker": {t: len(urls) for t, urls in sorted(hits.items())},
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
            raw_link = release_link(ticker, row)
            if ticker in ISSUER_FEEDS and not issuer_release_url(ticker, raw_link):
                continue
            link = urlsplit(raw_link)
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
        body = unescape(re.sub(r"<[^>]*>", " ", release_text(ticker, row))).strip()
        if body and body != row["title"].strip():
            complete.add(link.path)
    newest = max(dated.values(), default=None)
    return {
        "original_links": len(links),
        "dated": len(dated),
        "with_evidence": len(complete),
        "latest_utc": newest.isoformat() if newest else None,
    }


class _ReleasePage(HTMLParser):
    def __init__(self, title: str):
        super().__init__()
        self.title = " ".join(title.split())
        self.description = self.paragraph = ""
        self.in_release = self.in_paragraph = self.hidden_text = self.in_list = False

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "meta" and fields.get("property") == "og:description":
            self.description = (fields.get("content") or "").strip()
        if tag == "article":
            self.in_release = not {"full-news-article", "newsroom-article-body"}.isdisjoint(
                (fields.get("class") or "").split()
            )
        if tag in {"script", "style"}:
            self.hidden_text = True
        if not self.in_release or self.hidden_text:
            return
        if tag == "p" and not self.paragraph.strip():
            self.in_paragraph = True
        # Some issuer releases open with a dateline followed by the actual results in a list.
        if tag in {"ul", "ol"} and (
            self.paragraph.endswith(":")
            or self.paragraph.casefold() == "news summary"
            or (
                not self.paragraph
                and {"bwlistdisc", "bwlistsquare"}.intersection((fields.get("class") or "").split())
            )
        ):
            self.in_list = True
        if tag == "li" and self.in_list and len(self.paragraph) < 8000:
            self.paragraph = self.paragraph.rstrip() + " "
            self.in_paragraph = True

    def handle_data(self, data):
        if self.in_paragraph and not self.hidden_text:
            self.paragraph += data[: 8000 - len(self.paragraph)]

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden_text = False
        if tag in {"p", "li", "article"} and self.in_paragraph:
            self.in_paragraph = False
            self.paragraph = " ".join(self.paragraph.split())
            if self.paragraph == self.title:
                self.paragraph = ""
        if tag in {"ul", "ol", "article"}:
            self.in_list = False
        if tag == "article":
            self.in_release = False


def _fetch(client, url: str, limit: int) -> bytes:
    request = Request(url, headers={"User-Agent": "news-agent/0.1 (market-research RSS reader)"})
    with client.open(request, timeout=12) as response:
        if response.url != url:
            raise ValueError("Unexpected redirect")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Response exceeds size limit")
    return data


def check_page(client, ticker: str, entries: list, now: datetime) -> str:
    """Check one original description. Never follow an arbitrary URL supplied by a feed."""
    for entry in entries:
        link = release_link(ticker, entry)
        if not issuer_release_url(ticker, link):
            continue
        if not check_releases(ticker, [entry], now)["dated"]:
            continue
        page = _ReleasePage(entry["title"])
        page.feed(_fetch(client, link, 2_500_000).decode("utf-8", "replace"))
        page.close()
        if len(page.description) >= 30 and page.description != entry["title"].strip():
            return "description_found"
        if len(page.paragraph.strip()) >= 30 and page.paragraph.strip() != entry["title"].strip():
            return "article_paragraph_found"
        return "no_description"
    return "no_eligible_link"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def probe(members: list[dict], *, headlines: bool = False, pages: bool = False) -> dict:
    client = build_opener(_NoRedirect)
    symbols = {s for m in members for s in [m["ticker"], *m.get("aliases", [])]}
    identities = {(m["ticker"], m["issuer_id"]) for m in members}
    results = {}
    feeds = {"halts": HALTS, **{t: r[0] for t, r in RELEASES.items()}}
    if headlines:
        feeds["gdelt"] = GAL
    for key, url in feeds.items():
        try:
            limit = 12_000_000 if key == "gdelt" else 4_000_000
            feed = feedparser.parse(_fetch(client, url, limit))
            if not feed.version or feed.bozo or (key != "halts" and not feed.entries):
                raise ValueError("Invalid feed")
            now = datetime.now(UTC)
            if key == "gdelt":
                result = check_headlines(feed.entries, members)
                result["feed_updated"] = feed.feed.get("updated")
            elif key == "halts":
                if feed.feed.get("ndaq_numitems") != str(len(feed.entries)):
                    raise ValueError("Missing or truncated halt feed")
                result = check_halts(feed.entries, now, symbols)
                if not members:
                    del result["matched_symbols"]
            else:
                result = check_releases(key, feed.entries, now)
                if members:
                    result["candidate_match"] = (key, RELEASES[key][2]) in identities
                if pages and key in PAGE_FEEDS and not result["with_evidence"]:
                    try:
                        result["page_check"] = check_page(client, key, feed.entries, now)
                    except (OSError, ValueError) as exc:
                        result["page_check"] = type(exc).__name__
            results[key] = {"rows": len(feed.entries), **result}
        except HTTPError as exc:
            results[key] = {"http_error": exc.code}
        except (OSError, ValueError) as exc:
            results[key] = {"error": type(exc).__name__}
    return {"scope": "public_sample_only", "sources": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, help="Optional private candidate JSON")
    parser.add_argument("--headlines", action="store_true", help="Check GDELT discovery coverage")
    parser.add_argument("--pages", action="store_true", help="Sample one press page per empty feed")
    args = parser.parse_args()
    if args.headlines and not args.candidate:
        parser.error("--headlines requires --candidate")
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
                    and isinstance(row.get("name", ""), str)
                    and isinstance(row.get("news_names", []), list)
                    and all(isinstance(n, str) for n in row.get("news_names", []))
                    and isinstance(row.get("aliases", []), list)
                    and all(isinstance(s, str) for s in row.get("aliases", []))
                    for row in rows
                )
            ):
                parser.error("Expected issuer IDs, tickers and optional alias lists")
        except (OSError, KeyError, TypeError, ValueError):
            parser.error("Unreadable candidate file")
    print(json.dumps(probe(rows, headlines=args.headlines, pages=args.pages), indent=2))


if __name__ == "__main__":
    main()
