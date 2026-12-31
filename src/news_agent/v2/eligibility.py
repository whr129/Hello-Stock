"""Local source and event gates applied before paid research assessment."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from news_agent.ingestion.polling import poll_time
from news_agent.storage.models import Source
from news_agent.v2.feed_catalog import (
    ALERT_ISSUERS,
    ISSUER_FEEDS,
    ISSUER_FRESHNESS,
    issuer_release_url,
    issuer_source_ticker,
)
from news_agent.v2.models import MarketObservation

FEEDS = {
    "sec_suspensions": ("www.sec.gov", "/enforcement-litigation/trading-suspensions/rss"),
    "fed_policy": ("www.federalreserve.gov", "/feeds/press_monetary.xml"),
    "bls_cpi": ("www.bls.gov", "/feed/cpi.rss"),
    "bls_jobs": ("www.bls.gov", "/feed/empsit.rss"),
    "sec_8k": ("www.sec.gov", "/cgi-bin/browse-edgar"),
}

MACRO_FEEDS = ("fed_policy", "bls_cpi", "bls_jobs")


def issuer_pages_current(config: dict, earliest: datetime, cutoff: datetime) -> bool:
    """Every current detail page must have a successful check inside the coverage window."""
    checks = config.get("issuer_page_checks", {})
    if config.get("issuer_pending_pages") or not isinstance(checks, dict):
        return False
    for value in checks.values():
        checked = poll_time(value)
        if checked is None or not earliest <= checked <= cutoff:
            return False
    return True


@dataclass(frozen=True)
class Eligibility:
    eligible: bool
    reason: str
    policy_key: str | None = None


def approved_source(source: Source) -> str | None:
    if issuer_source_ticker(source):
        return "issuer_release"
    config = source.config or {}
    kind = config.get("research_review_kind")
    if (
        source.owner_user_id is not None
        or not source.enabled
        or config.get("research_enabled") is not True
        or not isinstance(kind, str)
        or kind not in FEEDS
    ):
        return None
    feed = config.get("feed_url") or source.external_account or source.url
    if feed != source.url or source.provider not in {None, "rss"}:
        return None
    url = urlsplit(source.url)
    if (
        url.scheme != "https"
        or url.username
        or url.password
        or url.netloc.lower() != FEEDS[kind][0]
        or url.path != FEEDS[kind][1]
    ):
        return None
    if kind == "sec_8k":
        query = parse_qs(url.query, keep_blank_values=True)
        if query.get("action") != ["getcurrent"] or query.get("type") != ["8-K"]:
            return None
    elif url.query:
        return None
    return kind


def review_eligibility(
    source: Source,
    observation: MarketObservation,
    *,
    member_issuer_ids: set[str],
    direct_issuer_ids: set[str],
    now: datetime,
) -> Eligibility:
    kind = approved_source(source)
    if kind is None:
        return Eligibility(False, "source_not_approved")
    if not observation.public or observation.source_id != source.id:
        return Eligibility(False, "source_identity_mismatch", kind)
    url = urlsplit(observation.url or "")
    ticker = issuer_source_ticker(source) if kind == "issuer_release" else None
    host = urlsplit(ISSUER_FEEDS[ticker][0]).netloc if ticker else FEEDS[kind][0]
    if url.scheme != "https" or url.netloc.lower() != host:
        return Eligibility(False, "article_origin_mismatch", kind)
    times = [observation.published_at, observation.observed_at, now]
    if any(t is None or t.tzinfo is None or t.utcoffset() is None for t in times):
        return Eligibility(False, "unknown_timestamp", kind)
    if observation.published_at > now or observation.observed_at > now:
        return Eligibility(False, "future_evidence", kind)
    metadata = observation.metadata_json or {}
    if (
        metadata.get("partial_history")
        or metadata.get("backfill")
        or metadata.get("historical_partial")
    ):
        return Eligibility(False, "historical_backfill", kind)
    if not observation.excerpt or not observation.title:
        return Eligibility(False, "missing_facts", kind)
    if kind.startswith("sec_") and not (direct_issuer_ids & member_issuer_ids):
        return Eligibility(False, "outside_universe", kind)
    if kind == "issuer_release":
        issuer_id = ISSUER_FEEDS[ticker][2]
        if now - observation.published_at > ISSUER_FRESHNESS:
            return Eligibility(False, "stale_issuer_release", kind)
        if (
            issuer_id not in member_issuer_ids
            or direct_issuer_ids != {issuer_id}
            or metadata.get("issuer_id") != issuer_id
            or metadata.get("issuer_ticker") != ticker
        ):
            return Eligibility(False, "outside_universe", kind)
        if not issuer_release_url(ticker, observation.url):
            return Eligibility(False, "not_issuer_release", kind)
        if len(observation.excerpt.strip()) < 30:
            return Eligibility(False, "missing_facts", kind)
        if re.search(
            r"webcast|conference|fireside|to (?:announce|report|present)|"
            r"award|named (?:a |to )|sponsor|celebrat|sweepstakes|^(?:draft|withdrawn)\s*:",
            observation.title, re.I,
        ):
            return Eligibility(False, "promotional_or_calendar_release", kind)
    elif kind == "sec_8k":
        items = metadata.get("filing_items", [])
        accession = str(metadata.get("accession_number", ""))
        supported = {"1.01", "1.03", "2.02"}
        if (
            metadata.get("filing_form") not in {"8-K", "8-K/A"}
            or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession)
            or not isinstance(items, list)
            or not supported.intersection(map(str, items))
            or not url.path.startswith("/Archives/edgar/data/")
        ):
            return Eligibility(False, "filing_item_not_eligible", kind)
    elif kind == "sec_suspensions":
        if not (
            url.path.startswith("/files/litigation/suspensions/")
            or url.path.startswith("/litigation/suspensions/")
            or url.path.startswith("/enforcement-litigation/trading-suspensions/")
        ) or not metadata.get("release_id"):
            return Eligibility(False, "unverified_suspension", kind)
    elif kind == "fed_policy":
        if not re.fullmatch(r"/newsevents/pressreleases/monetary\d{8}[a-z]\.htm", url.path):
            return Eligibility(False, "not_policy_release", kind)
        if not re.search(
            r"(?:FOMC|Federal Reserve) (?:issues|releases).*statement", observation.title, re.I
        ):
            return Eligibility(False, "not_policy_decision", kind)
    else:
        name = "cpi" if kind == "bls_cpi" else "empsit"
        if not re.fullmatch(rf"/news\.release/(?:archives/)?{name}(?:_\d{{8}})?\.htm", url.path):
            return Eligibility(False, "not_statistical_release", kind)
    return Eligibility(True, "eligible", kind)


def article_review_eligibility(
    source: Source,
    article: object,
    *,
    member_issuer_ids: set[str],
    direct_issuer_ids: set[str],
    now: datetime,
) -> Eligibility:
    """Apply the same gate to legacy alert input without storing or calling a model."""
    observation = MarketObservation(
        source_id=getattr(article, "source_id", None),
        public=source.owner_user_id is None,
        url=getattr(article, "url", None),
        title=getattr(article, "title", ""),
        excerpt=getattr(article, "extracted_text", None),
        published_at=getattr(article, "published_at", None),
        observed_at=getattr(article, "created_at", None),
        metadata_json=getattr(article, "provider_metadata", None) or {},
    )
    return review_eligibility(
        source,
        observation,
        member_issuer_ids=member_issuer_ids,
        direct_issuer_ids=direct_issuer_ids,
        now=now,
    )


def alert_article_eligibility(source: Source, article: object, now: datetime) -> Eligibility:
    """Official alert coverage is independent of the evaluation roster."""
    if source.provider == "issuer_rss" and issuer_source_ticker(source) not in ALERT_ISSUERS:
        return Eligibility(False, "outside_alert_coverage")
    if (
        getattr(article, "source_verified", False) is not True
        or (getattr(article, "provider_metadata", None) or {}).get("publication_time_recovered")
    ):
        return Eligibility(False, "unverified_article")
    symbols = {ticker: row[2] for ticker, row in ISSUER_FEEDS.items()}
    direct = {
        symbols[ticker]
        for ticker in getattr(article, "related_tickers", None) or ()
        if ticker in symbols
    }
    return article_review_eligibility(
        source, article, member_issuer_ids=set(symbols.values()),
        direct_issuer_ids=direct, now=now,
    )
