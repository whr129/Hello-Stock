"""Bounded retrieval of permitted publisher pages and exact narrative paragraphs."""

import asyncio
import gzip
import io
import ipaddress
import json
import math
import re
import socket
import ssl
from asyncio import sleep
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPSConnection
from time import monotonic
from urllib.parse import quote, unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from news_agent.discovery.coverage import Policy
from news_agent.ingestion.cleaning import canonical_article_url, clean_article_text

AGENT = "HelloStockCheck"
TLS = ssl.create_default_context()
MAX_BYTES = 2_500_000
MAX_TEXT = 64_000


class DownloadError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Download:
    paragraphs: tuple[str, ...]
    published_at: datetime


def allowed(text: str, path: str) -> tuple[bool, float]:
    """Check the named agent and wildcard exclusions, including wildcard paths."""
    rules = RobotFileParser()
    rules.parse(text.splitlines())
    if not rules.can_fetch(AGENT, path):
        return False, 0
    agents = []
    started = False
    delay = 1.0
    for line in text.splitlines():
        key, _, value = line.partition("#")[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if started:
                agents = []
            agents.append(value.lower())
            started = False
        elif key == "crawl-delay" and any(a == "*" or a in AGENT.lower() for a in agents):
            started = True
            try:
                value = float(value)
                if not math.isfinite(value) or value < 0:
                    return False, 0
                delay = max(delay, value)
            except ValueError:
                return False, 0
        elif key in ("disallow", "allow"):
            started = True
            if (
                key != "disallow"
                or not value
                or not any(a == "*" or a in AGENT.lower() for a in agents)
            ):
                continue
            # Treat ambiguous allow exceptions conservatively.
            if value.count("*") > 8:
                return False, 0
            pieces = unquote(value.removesuffix("$")).split("*")
            decoded = unquote(path)
            if not decoded.startswith(pieces[0]):
                continue
            position = len(pieces[0])
            for index, piece in enumerate(pieces[1:], 1):
                found = (
                    len(decoded) - len(piece)
                    if index == len(pieces) - 1 and value.endswith("$")
                    and decoded.endswith(piece)
                    else decoded.find(piece, position)
                )
                if found < position:
                    break
                position = found + len(piece)
            else:
                if value.endswith("$") and position != len(decoded):
                    continue
                return False, 0
    return True, max(delay, rules.crawl_delay(AGENT) or 0)


def get(host: str, target: str, limit: int) -> tuple[int, str, bytes, str]:
    # Connect to the checked address, keeping the hostname for TLS verification.
    addr = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(a[4][0]) for a in addr]
    if not ips or any(
        not ip.is_global or ip.is_multicast or ip.is_reserved
        or (ip.version == 6 and (ip.sixtofour or ip.teredo)) for ip in ips
    ):
        raise ValueError("nonpublic")

    def connect(*_):
        family, kind, protocol, _, address = addr[0]
        sock = socket.socket(family, kind, protocol)
        try:
            sock.settimeout(8)
            sock.connect(address)
            return sock
        except BaseException:
            sock.close()
            raise

    conn = HTTPSConnection(host, context=TLS, timeout=8)
    conn._create_connection = connect
    start = monotonic()
    try:
        conn.request("GET", target, headers={"User-Agent": AGENT + "/1.0", "Connection": "close"})
        response = conn.getresponse()
        kind = response.headers.get_content_type()
        if response.status != 200:
            return response.status, kind, b"", ""
        if response.getheader("Content-Encoding", "identity").lower() not in ("identity", "gzip"):
            raise ValueError("encoding")
        length = response.getheader("Content-Length")
        if length and (not length.isdigit() or int(length) > limit):
            raise ValueError("limit")
        data = bytearray()
        while chunk := response.read1(65536):
            data.extend(chunk)
            if len(data) > limit or monotonic() - start > 18:
                raise ValueError("limit")
        if length and len(data) != int(length):
            raise ValueError("incomplete")
        if response.getheader("Content-Encoding", "").lower() == "gzip":
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(limit + 1)
            if len(data) > limit:
                raise ValueError("limit")
        return 200, kind, bytes(data), response.headers.get_content_charset() or "utf-8"
    finally:
        conn.close()


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titles = []
        self.dates = []
        self.paragraphs = []
        self.stack = []
        self.active = None
        self.parts = []
        self.scope = 0
        self.blocks = []
        self.article = False
        self.article_count = 0
        self.main = False
        self.site_name = ""
        self.jsonld = []
        self.script = None

    def handle_starttag(self, tag, attrs):
        if len(self.stack) > 128 or len(self.titles) > 64:
            raise ValueError("page complexity")
        attr = dict(attrs)
        if (
            tag == "script" and (attr.get("type") or "").lower() == "application/ld+json"
            and not any(h for _, h in self.stack)
        ):
            self.script = []
        hidden = (
            any(h for _, h in self.stack)
            or tag in {"script", "style", "template", "noscript", "nav", "footer", "header",
                       "aside", "form", "iframe", "object", "svg", "blockquote"}
            or "hidden" in attr
            or str(attr.get("aria-hidden", "")).lower() == "true"
            or attr.get("role") in {"navigation", "complementary", "contentinfo", "banner"}
            or set((attr.get("class") or "").split()) & {
                "related-articles", "related-stories", "recommended-content", "comments",
            }
            or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                              attr.get("style") or "", re.I))
        )
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                       "meta", "param", "source", "track", "wbr"}:
            self.stack.append((tag, hidden))
        if hidden:
            return
        self.article |= tag == "article"
        self.article_count += tag == "article"
        self.main |= tag == "main"
        if tag in {"p", "li", "title", "h1"}:
            self.active, self.parts = tag, []
            self.scope = 2 if any(t == "article" for t, _ in self.stack) else (
                1 if any(t == "main" for t, _ in self.stack) else 0
            )
        elif tag == "br" and self.active:
            self.parts.append(" ")
        if tag == "meta":
            key = attr.get("property") or attr.get("itemprop") or attr.get("name")
            val = attr.get("content")
            if val and key in ("og:title", "twitter:title"):
                self.titles.append(val)
            if val and key == "og:site_name":
                self.site_name = clean_article_text(val)
            if val and key in ("article:published_time", "datePublished", "pubdate", "publishdate"):
                self.dates.append(val)
        if tag == "time" and attr.get("itemprop") == "datePublished" and attr.get("datetime"):
            self.dates.append(attr["datetime"])

    def handle_data(self, value):
        if self.script is not None:
            self.script.append(value)
        if self.active and not any(h for _, h in self.stack):
            self.parts.append(value)

    def handle_endtag(self, tag):
        if tag == "script" and self.script is not None:
            self.jsonld.append("".join(self.script))
            self.script = None
        if self.active == tag and not any(h for _, h in self.stack):
            value = clean_article_text("".join(self.parts))
            if tag in {"title", "h1"}:
                self.titles.append(value)
            elif len(value) >= 40 and not re.search(
                r"@|\b(?:press office|media enquiries|contact us|sign up|subscribe)\b", value, re.I
            ):
                self.blocks.append((self.scope, value))
            self.active = None
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                self.stack = self.stack[:index]
                break

    def close(self):
        super().close()
        scope = 2 if self.article else 1 if self.main else 0
        self.paragraphs = list(dict.fromkeys(text for level, text in self.blocks if level == scope))


def _title(text: str, site_name: str) -> str:
    if site_name:
        text = re.sub(
            r"\s+(?:\||[-–—])\s+" + re.escape(site_name) + r"\s*$", "", text, flags=re.I
        )
    return re.sub(r"[\W_]+", "", text.casefold())[:300]


def _parse(html: str, *, url: str | None = None) -> Page:
    page = Page()
    page.feed(html)
    page.close()
    for script in page.jsonld:
        if len(script) > 128_000:
            continue
        try:
            nodes = json.loads(script)
        except (ValueError, RecursionError):
            continue
        nodes = nodes if isinstance(nodes, list) else [nodes]
        # Only top-level article entities qualify. Related items cannot date the current page.
        nodes = [
            item for node in nodes if isinstance(node, dict)
            for item in (node.get("@graph", []) if isinstance(node.get("@graph"), list) else [node])
        ]
        for node in nodes[:128]:
            if not isinstance(node, dict):
                continue
            types = node.get("@type", [])
            types = [types] if isinstance(types, str) else types
            if not isinstance(types, list) or not any(t in {
                "Article", "NewsArticle", "ReportageNewsArticle", "AnalysisNewsArticle",
            } for t in types if isinstance(t, str)):
                continue
            headline = node.get("headline") or node.get("name")
            if not isinstance(headline, str) or _title(headline, page.site_name) not in {
                _title(t, page.site_name) for t in page.titles
            }:
                continue
            locators = [node.get("url"), node.get("mainEntityOfPage")]
            locators = [v.get("@id") if isinstance(v, dict) else v for v in locators]
            if url and any(
                isinstance(v, str) and urljoin(url, v).split("#", 1)[0] != url for v in locators
            ):
                continue
            value = node.get("datePublished")
            if isinstance(value, str):
                page.dates.append(value)
    return page


def _timestamp(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return parsedate_to_datetime(value)


def measure(html: str, title: str, observed: str, *, page: Page | None = None) -> dict:
    page = page or _parse(html)

    original = _title(title, page.site_name)
    similarity = max(
        (SequenceMatcher(None, original, _title(t, page.site_name)).ratio() for t in page.titles),
        default=0,
    )
    ages = set()
    for stamp in page.dates:
        try:
            ages.add(
                (
                    datetime.fromisoformat(observed).date() - _timestamp(stamp).date()
                ).days
            )
        except ValueError:
            continue
    age = ages.pop() if len(ages) == 1 else ""
    paras = set(page.paragraphs)
    chars = sum(map(len, paras))
    if re.search(
        r'"isAccessibleForFree"\s*:\s*"?false|subscribe to (?:continue reading|'
        r'read the full (?:story|article))|sign in to continue reading',
        html,
        re.I,
    ):
        status = "restricted"
    elif similarity < 0.72 or len(original) < 8:
        status = "different_title"
    elif len(paras) < 3 or chars < 500:
        status = "thin"
    else:
        status = "readable"
    return dict(
        status=status,
        similarity=round(similarity, 3),
        chars=chars,
        paragraphs=len(paras),
        age_days=age,
    )


def _robots(url: str, observed_at: datetime, policy: Policy) -> tuple[str, float]:
    now = datetime.now(UTC)
    if observed_at.utcoffset() is None or observed_at > now:
        raise DownloadError("invalid_observation")
    if canonical_article_url(url) != url or not policy.admits(url, now):
        raise DownloadError("policy_denied")
    parts = urlsplit(url)
    if parts.path.startswith("//"):
        raise DownloadError("invalid_url")
    target = quote(parts.path, safe="/%:@-._~!$&'()*+,;=")
    code, kind, raw, _ = get(policy.host, "/robots.txt", 512_000)
    if code == 200 and kind == "text/plain":
        permit, delay = allowed(raw.decode("utf-8-sig", "strict"), target)
        if not permit or delay > 15:
            raise DownloadError("robots_excluded")
    elif code in (404, 410):
        delay = 1
    else:
        raise DownloadError("robots_unconfirmed")
    return target, delay


def _page(url: str, target: str, title: str, observed_at: datetime, policy: Policy) -> Download:
    if not policy.admits(url, datetime.now(UTC)):
        raise DownloadError("policy_denied")
    code, kind, raw, charset = get(policy.host, target, MAX_BYTES)
    if code != 200:
        raise DownloadError("redirect" if 300 <= code < 400 else "http_error")
    if kind not in ("text/html", "application/xhtml+xml"):
        raise DownloadError("non_html")
    html = raw.decode(charset, "strict")
    page = _parse(html, url=url)
    quality = measure(html, title, observed_at.isoformat(), page=page)
    if quality["status"] != "readable":
        raise DownloadError(quality["status"])
    if page.article_count > 1:
        raise DownloadError("ambiguous_body")
    if len(page.paragraphs) > 500 or sum(map(len, page.paragraphs)) > MAX_TEXT:
        raise DownloadError("text_limit")
    timestamps = set()
    for value in page.dates:
        try:
            stamp = _timestamp(value)
            if stamp.utcoffset() is None:
                raise ValueError("date precision")
            timestamps.add(stamp.astimezone(UTC))
        except ValueError as exc:
            raise DownloadError("ambiguous_date") from exc
    if len(timestamps) != 1:
        raise DownloadError("ambiguous_date" if timestamps else "missing_date")
    stamp = timestamps.pop()
    if not timedelta() <= observed_at - stamp <= timedelta(days=3):
        raise DownloadError("publication_window")
    if not policy.admits(url, datetime.now(UTC)):
        raise DownloadError("policy_denied")
    return Download(tuple(page.paragraphs), stamp)


async def download(
    url: str, title: str, observed_at: datetime, policy: Policy, *,
    before_get: Callable[[float], Awaitable[bool]] | None = None,
) -> Download:
    """Read one permitted page. All rejected bodies are discarded before returning."""
    try:
        async with asyncio.timeout(60):
            if before_get and not await before_get(1):
                raise DownloadError("stale")
            target, delay = await asyncio.to_thread(_robots, url, observed_at, policy)
            await sleep(delay)
            if before_get and not await before_get(delay):
                raise DownloadError("stale")
            return await asyncio.to_thread(_page, url, target, title, observed_at, policy)
    except DownloadError:
        raise
    except TimeoutError:
        raise DownloadError("timeout") from None
    except Exception:
        raise DownloadError("network") from None
