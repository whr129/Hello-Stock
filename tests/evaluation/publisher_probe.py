"""One read-only, no-retention page check per host on the frozen GDELT sample."""

import csv
import gzip
import hashlib
import io
import ipaddress
import json
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from difflib import SequenceMatcher
from html.parser import HTMLParser
from http.client import HTTPSConnection
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import quote, unquote, urlsplit
from urllib.robotparser import RobotFileParser

from news_agent.ingestion.cleaning import canonical_article_url

ROOT = Path("data/publisher-eval-20261231")
MANIFEST = "146dbde50523e406e286adf3d9b7b7b2c220a7526e3745f858bf918a93c388b4"
AGENT = "HelloStockCheck"
TLS = ssl.create_default_context()


def allowed(text: str, path: str) -> tuple[bool, int]:
    """Check the named agent and wildcard exclusions, including wildcard paths."""
    rules = RobotFileParser()
    rules.parse(text.splitlines())
    if not rules.can_fetch(AGENT, path):
        return False, 0
    agents = []
    started = False
    for line in text.splitlines():
        key, _, value = line.partition("#")[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if started:
                agents = []
            agents.append(value.lower())
            started = False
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
            pattern = re.escape(unquote(value.removesuffix("$"))).replace(r"\*", ".*")
            if re.match(pattern + ("$" if value.endswith("$") else ""), unquote(path)):
                return False, 0
    return True, max(1, rules.crawl_delay(AGENT) or 0)


def get(host: str, target: str, limit: int) -> tuple[int, str, bytes, str]:
    # Connect to the checked address, keeping the hostname for TLS verification.
    addr = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addr or not all(ipaddress.ip_address(a[4][0]).is_global for a in addr):
        raise ValueError("nonpublic")
    conn = HTTPSConnection(host, context=TLS, timeout=8)
    conn._create_connection = lambda *_: socket.create_connection(addr[0][4][:2], timeout=8)
    start = monotonic()
    try:
        conn.request("GET", target, headers={"User-Agent": AGENT + "/1.0", "Connection": "close"})
        response = conn.getresponse()
        kind = response.headers.get_content_type()
        if response.status != 200:
            return response.status, kind, b"", ""
        if response.getheader("Content-Encoding", "identity").lower() not in ("identity", "gzip"):
            raise ValueError("encoding")
        data = bytearray()
        while chunk := response.read1(65536):
            data.extend(chunk)
            if len(data) > limit or monotonic() - start > 18:
                raise ValueError("limit")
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
        super().__init__()
        self.titles = []
        self.dates = []
        self.paragraphs = []
        self.hidden = []
        self.active = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "noscript", "nav", "footer", "aside", "form"}:
            self.hidden.append(tag)
        if self.hidden:
            return
        if tag in {"p", "title", "h1"}:
            self.active, self.parts = tag, []
        if tag == "meta":
            attr = dict(attrs)
            key = attr.get("property") or attr.get("itemprop") or attr.get("name")
            val = attr.get("content")
            if val and key in ("og:title", "twitter:title"):
                self.titles.append(val)
            if val and key in ("article:published_time", "datePublished", "pubdate", "publishdate"):
                self.dates.append(val)

    def handle_data(self, value):
        if self.active and not self.hidden:
            self.parts.append(value)

    def handle_endtag(self, tag):
        if tag in self.hidden:
            self.hidden = self.hidden[: self.hidden.index(tag)]
        elif self.active == tag:
            value = " ".join("".join(self.parts).split())
            if tag != "p":
                self.titles.append(value)
            elif len(value) >= 40:
                self.paragraphs.append(value)
            self.active = None


def measure(html: str, title: str, observed: str) -> dict:
    page = Page()
    page.feed(html)
    page.close()

    def norm(text):
        return re.sub(r"[\W_]+", "", text.casefold())[:300]

    original = norm(title)
    similarity = max(
        (SequenceMatcher(None, original, norm(t)).ratio() for t in page.titles), default=0
    )
    dates = page.dates + re.findall(r'"datePublished"\s*:\s*"([^"]{10,40})"', html)
    ages = set()
    for stamp in dates:
        try:
            ages.add(
                (
                    datetime.fromisoformat(observed).date() - datetime.fromisoformat(stamp).date()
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


def probe(item):
    row, url = item
    host = row["host"]
    result = dict(
        host=host,
        id=row["id"],
        digest=row["url_hash"],
        robots="",
        http="",
        status="",
        size="",
        ms="",
        similarity="",
        chars="",
        paragraphs="",
        age_days="",
    )
    phase = "robots"
    try:
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or parts.netloc != host
            or not parts.path.startswith("/")
            or parts.path.startswith("//")
            or canonical_article_url(url) != url
            or hashlib.sha256(url.encode()).hexdigest() != row["url_hash"]
        ):
            raise ValueError("url")
        target = quote(parts.path, safe="/%:@-._~!$&'()*+,;=")
        if parts.query:
            target += "?" + quote(parts.query, safe="=&%")
        code, kind, raw, _ = get(host, "/robots.txt", 512000)
        result["robots"] = code
        if code == 200 and kind == "text/plain":
            permit, delay = allowed(raw.decode("utf-8-sig", "replace"), target)
            if not permit or delay > 15:
                return dict(result, status="robots_excluded")
        elif code in (404, 410):
            delay = 1
        else:
            return dict(result, status="robots_unconfirmed")
        sleep(delay)
        phase = "article"
        start = monotonic()
        code, kind, raw, charset = get(host, target, 2_500_000)
        result.update(http=code, ms=round(1000 * (monotonic() - start)), size=len(raw))
        if code != 200:
            return dict(result, status="redirect" if 300 <= code < 400 else "http_error")
        if kind not in ("text/html", "application/xhtml+xml"):
            return dict(result, status="non_html")
        result.update(measure(raw.decode(charset, "replace"), row["title"], row["date"]))
    except Exception as error:
        result["status"] = phase + "_" + type(error).__name__
    return result


def main():
    manifest = (ROOT / "probe.json").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != MANIFEST:
        raise ValueError("Unreviewed manifest")
    batch = json.loads(manifest)
    if len({r["host"] for r, _ in batch}) != len(batch) or len(batch) != 368:
        raise ValueError("Unexpected hosts")
    with (ROOT / "downloads.csv").open("x") as stream, ThreadPoolExecutor(8) as pool:
        for i, result in enumerate(pool.map(probe, batch)):
            if not i:
                writer = csv.DictWriter(stream, fieldnames=list(result), lineterminator="\n")
                writer.writeheader()
            writer.writerow(result)
            stream.flush()
            if i % 50 == 0:
                print("checked", i + 1, flush=True)


if __name__ == "__main__":
    main()
