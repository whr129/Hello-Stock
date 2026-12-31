"""One read-only, no-retention page check per host on the frozen GDELT sample."""

import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import quote, urlsplit

from news_agent.ingestion.cleaning import canonical_article_url
from news_agent.ingestion.publisher import allowed, get, measure

ROOT = Path("data/publisher-eval-20261231")
MANIFEST = "146dbde50523e406e286adf3d9b7b7b2c220a7526e3745f858bf918a93c388b4"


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
