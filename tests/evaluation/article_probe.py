"""Download the fixed, licensed CMA article holdout without API keys or database access."""

import argparse
import csv
import hashlib
import json
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from time import perf_counter, sleep
from urllib.parse import urlsplit

import httpx

from news_agent.ingestion.cleaning import clean_article_text

SOURCES = Path(__file__).with_name("benchmarks") / "articles.csv"
LICENCE = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"
ATTRIBUTION = "Contains public sector information licensed under the Open Government Licence v3.0."
MAX_BYTES = 512_000


class ArticleText(HTMLParser):
    """Keep narrative paragraphs and list items, excluding quotations and contact details."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = []
        self.parts = []
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag in {"blockquote", "script", "style", "template"}:
            self.hidden.append(tag)
        if tag in {"p", "li"} and not self.hidden:
            self.parts = []

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag in self.hidden:
            self.hidden = self.hidden[: self.hidden.index(tag)]
            return
        if tag in {"p", "li"} and not self.hidden:
            value = clean_article_text(" ".join(self.parts))
            if value and not re.search(
                r"said\s*:$|@|\b(?:press office|media enquiries)\b", value, re.I
            ):
                self.blocks.append(value)
            self.parts = []


def article(payload: dict, source: dict, now: datetime) -> dict:
    path = urlsplit(source["url"]).path
    if (
        payload.get("base_path") != path
        or payload.get("title") != source["title"]
        or payload.get("document_type") != "press_release"
        or payload.get("locale") != "en"
        or payload.get("withdrawn_notice")
        or not any(
            org.get("base_path") == "/government/organisations/competition-and-markets-authority"
            for org in payload.get("links", {}).get("organisations", [])
        )
    ):
        raise ValueError("identity_or_status")
    dates = [
        datetime.fromisoformat(payload[key]) for key in ("first_published_at", "public_updated_at")
    ]
    if any(at.utcoffset() is None or at > now for at in dates) or dates[1] < dates[0]:
        raise ValueError("invalid_date")
    html = payload.get("details", {}).get("body")
    if not isinstance(html, str) or not 200 <= len(html) <= 100_000:
        raise ValueError("invalid_body")
    parser = ArticleText()
    parser.feed(html)
    parser.close()
    body = "\n".join(parser.blocks)
    if len(body.split()) < 80 or not any(
        company.casefold() in body.casefold() for company in source["company_hint"].split("|")
    ):
        raise ValueError("unusable_body")
    return dict(
        **source,
        published_at=dates[0].isoformat(),
        updated_at=dates[1].isoformat(),
        body=body,
        body_sha256=hashlib.sha256(body.encode()).hexdigest(),
        words=len(body.split()),
        licence=LICENCE,
        attribution=ATTRIBUTION,
    )


def download(client: httpx.Client, source: dict, now: datetime) -> dict:
    url = source["url"]
    if not re.fullmatch(r"https://www\.gov\.uk/government/news/[a-z0-9-]+", url):
        raise ValueError("unapproved_url")
    api = url.replace("/government/news/", "/api/content/government/news/", 1)
    start = perf_counter()
    with client.stream("GET", api, follow_redirects=False) as response:
        response.raise_for_status()
        if response.headers.get("content-type", "").split(";")[0] != "application/json":
            raise ValueError("invalid_content_type")
        raw = bytearray()
        for chunk in response.iter_bytes():
            raw.extend(chunk)
            if len(raw) > MAX_BYTES or perf_counter() - start > 30:
                raise ValueError("response_limit")
    result = article(json.loads(raw), source, now)
    return dict(
        result, downloaded_at=now.isoformat(), bytes=len(raw), seconds=perf_counter() - start
    )


def sources(cohort: str) -> list[dict]:
    # Keep expected actions, citations and body hashes out of the downloader.
    with SOURCES.open() as stream:
        return [
            {k: row[k] for k in ("id", "url", "title", "company_hint")}
            for row in csv.DictReader(stream)
            if row["cohort"] == cohort
        ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cohort = parser.add_mutually_exclusive_group()
    for name in ("holdout", "fresh", "validation", "blind", "lockbox"):
        cohort.add_argument(f"--{name}", dest="cohort", action="store_const", const=name)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    entries = sources(args.cohort or "sources")
    results = []
    with httpx.Client(
        timeout=15, headers={"User-Agent": "HelloStock-public-article-evaluation/1"}
    ) as client:
        for source in entries:
            sleep(0.11)  # GOV.UK permits at most ten requests per second.
            now = datetime.now(UTC)
            try:
                result = dict(download(client, source, now), status="usable")
            except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
                result = dict(**source, status="failed", error=type(exc).__name__)
            results.append(result)
    with (args.output / "bodies.jsonl").open("x") as output:
        for result in results:
            output.write(json.dumps(result, ensure_ascii=False) + "\n")
    print(
        json.dumps(dict(total=len(results), usable=sum(r["status"] == "usable" for r in results)))
    )


if __name__ == "__main__":
    main()
