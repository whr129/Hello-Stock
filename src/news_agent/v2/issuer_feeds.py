"""Collect dated company releases. Only the alert allowlist enters the alert article store."""

import argparse
import asyncio
import hashlib
import json
import re
from calendar import timegm
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from time import perf_counter
from urllib.request import build_opener

import feedparser
from sqlalchemy import select

from news_agent.ingestion.cleaning import clean_article_text, select_article_revision
from news_agent.ingestion.dedupe import content_hash
from news_agent.ingestion.errors import error_code, retry_after
from news_agent.ingestion.polling import poll_paused, poll_time, record_poll
from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Article, Source
from news_agent.storage.repositories import ArticleRepository
from news_agent.v2.capture import _lock, capture_item, mark_captured, source_identity
from news_agent.v2.eligibility import review_eligibility
from news_agent.v2.feed_catalog import (
    ALERT_ISSUERS,
    ISSUER_FEEDS,
    ISSUER_FRESHNESS,
    PAGE_FEEDS,
    _fetch,
    _NoRedirect,
    _ReleasePage,
    issuer_release_url,
    issuer_source_ticker,
    release_link,
    release_text,
    tesla_non_release,
)
from news_agent.v2.models import MarketObservation


def clean_text(value: str) -> str:
    return clean_article_text(value[:32_000])[:8000]


def _entry_timestamp(entry: dict, field: str) -> datetime | None:
    # Feedparser also parses date-only values and silently assumes midnight.
    if not re.search(
        r"\d{2}:\d{2}(?::\d{2})?\s*(?:UTC|GMT|Z|[+-]\d{2}:?\d{2})$",
        str(entry.get(field, "")).strip(),
    ):
        return None
    try:
        return datetime.fromtimestamp(timegm(entry[field + "_parsed"]), UTC)
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return None


def release_entry(ticker: str, entry: dict, now: datetime) -> dict | None:
    """Reject unknown publication dates and any link outside the issuer's release paths."""
    link = release_link(ticker, entry)
    if not issuer_release_url(ticker, link):
        return None
    title = clean_text(str(entry.get("title", "")))[:512]
    published = _entry_timestamp(entry, "published")
    if not title or published is None or published > now:
        return None
    body = clean_text(release_text(ticker, entry))
    if body == title:
        body = ""
    return {"url": link, "title": title, "text": body, "published_at": published}


def fetch_releases(
    ticker: str, *, limit: int, now: datetime,
    known_urls: set[str] | None = None, page_after: str | None = None,
    unseen_after: str | None = None,
    page_checks: dict[str, str] | None = None,
) -> dict:
    """Fetch bounded public text without following redirects or untrusted feed targets."""
    started = perf_counter()
    client = build_opener(_NoRedirect)
    data = feedparser.parse(_fetch(client, ISSUER_FEEDS[ticker][0], 4_000_000))
    if data.bozo or not data.version or not data.entries:
        raise ValueError("Invalid or empty RSS feed")
    items = []
    sampled_pages = 0
    checks = {}
    pending = 0
    page_error = retry_at = None
    skipped: Counter[str] = Counter()
    grouped = defaultdict(list)
    for entry in data.entries[:200]:
        item = release_entry(ticker, entry, now)
        if item is None:
            benign = ticker == "TSLA" and tesla_non_release(entry)
            skipped["non_release" if benign else "invalid_entry"] += 1
            continue
        updated = _entry_timestamp(dict(entry), "updated")
        if updated is not None and item["published_at"] < updated <= now:
            item["updated_at"] = updated
        grouped[item["url"]].append(item)
    candidates = []
    for rows in grouped.values():
        chosen = select_article_revision(rows, now=now)
        if chosen is None:
            skipped["conflicting_entries"] += 1
            continue
        if len(rows) > 1:
            skipped["duplicate"] += len(rows) - 1
        candidates.append(chosen)
    # Prioritize unseen pages, but reserve a recheck slot so a permanently broken
    # new page cannot starve corrections on previously captured URLs.
    inline = [item for item in candidates if len(item["text"]) >= 30]
    pages = [item for item in candidates if len(item["text"]) < 30]
    known = known_urls or set()
    unseen = [item for item in pages if item["url"] not in known]
    rechecks = [item for item in pages if item["url"] in known]
    for queue, cursor in ((unseen, unseen_after), (rechecks, page_after)):
        after = next((i + 1 for i, item in enumerate(queue) if item["url"] == cursor), 0)
        queue[:] = queue[after:] + queue[:after]
    new_slots = max(0, limit - 1)
    if limit == 1:
        # A single slot rotates the full queue so neither class can starve.
        after = next((i + 1 for i, item in enumerate(pages)
                      if item["url"] == page_after), 0)
        pages = pages[after:] + pages[:after]
    else:
        unseen.sort(key=lambda item: item["published_at"] < now - ISSUER_FRESHNESS)
        pages = unseen[:new_slots] + rechecks[:1] + unseen[new_slots:] + rechecks[1:]
    candidates = inline + pages
    blocked = False
    last_page_url = last_unseen_url = None
    for item in candidates:
        if len(item["text"]) < 30 and ticker in PAGE_FEEDS:
            # A changed title, date or teaser invalidates a previous check of the same URL.
            key = hashlib.sha256(json.dumps(item, default=str, sort_keys=True).encode()).hexdigest()
            if sampled_pages >= limit or blocked:
                skipped["page_limit"] += 1
                checked = poll_time((page_checks or {}).get(key))
                if item["url"] in known and checked and now - timedelta(hours=2) <= checked <= now:
                    checks[key] = checked.isoformat()
                else:
                    pending += 1
                continue
            sampled_pages += 1
            if limit == 1 or item["url"] in known:
                last_page_url = item["url"]
            else:
                last_unseen_url = item["url"]
            try:
                page = _ReleasePage(item["title"])
                page.feed(_fetch(client, item["url"], 2_500_000).decode("utf-8", "replace"))
                page.close()
                for value in (page.paragraph, page.description):
                    body = clean_text(value)
                    if len(body) >= 30 and body != item["title"]:
                        item["text"] = body
                        checks[key] = now.isoformat()
                        break
            except (OSError, ValueError) as exc:
                skipped["page_error"] += 1
                page_error = error_code(exc)
                retry_at = retry_after(exc, now + timedelta(seconds=perf_counter() - started))
                if retry_at or page_error in {"http_401", "http_403", "http_429"}:
                    blocked = True
                continue
        if len(item["text"]) < 30:
            skipped["missing_text"] += 1
            continue
        items.append(item)
    return {
        "items": items,
        "entries_examined": min(200, len(data.entries)),
        "unexamined_entries": max(0, len(data.entries) - 200),
        "last_page_url": last_page_url,
        "last_unseen_url": last_unseen_url,
        "sampled_pages": sampled_pages,
        "page_checks": checks,
        "pending_pages": pending,
        "page_errors": skipped["page_error"],
        "page_error": page_error,
        "retry_at": retry_at,
        "skipped": dict(skipped),
    }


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


async def _capture_release(
    session, source: Source, ticker: str, item: dict, observed: datetime
) -> None:
    item = dict(item)
    updated = item.pop("updated_at", None)
    url = item["url"]
    issuer_id = ISSUER_FEEDS[ticker][2]
    metadata = {
        "issuer_id": issuer_id,
        "issuer_ticker": ticker,
        "provider_key": url,
        "release_id": url,
        "event_type": "issuer_release",
    }
    if updated is not None:
        metadata["updated_parsed"] = updated.isoformat()
    if re.match(r"withdrawn\s*:", item["title"], re.I):
        metadata["withdrawn"] = True

    prior_id = await session.scalar(
        select(MarketObservation.id)
        .where(
            MarketObservation.source_identity == source_identity(source),
            MarketObservation.provider_key == url[:2048],
        )
        .order_by(MarketObservation.revision.desc())
        .limit(1)
    )
    observation = await capture_item(
        session, source, **item, observed_at=observed,
        archive_before=observed - ISSUER_FRESHNESS, metadata=metadata,
    )
    if ticker not in ALERT_ISSUERS or observation is None or observation.article_id is not None:
        return

    if observation.id == prior_id and (
        observation.title != item["title"] or observation.excerpt != item["text"]
        or observation.published_at != item["published_at"]
    ):
        return
    if not review_eligibility(
        source, observation, member_issuer_ids={issuer_id},
        direct_issuer_ids={issuer_id}, now=observed,
    ).eligible:
        # A rejected correction must invalidate any earlier queued alert.
        if prior_id is not None and observation.id != prior_id:
            article = await session.scalar(
                select(Article).where(Article.source_id == source.id, Article.url == url)
            )
            if article is not None:
                article.source_verified = False
        return

    article, _ = await ArticleRepository(session).upsert_article(
        source_id=source.id, url=url, title=item["title"], extracted_text=item["text"],
        published_at=item["published_at"],
        content_hash=content_hash(item["title"], item["text"], url),
        category="company_ir", related_tickers=[ticker],
        provider_metadata=metadata | {"observation_id": observation.id},
    )
    # Pre-upgrade observations stay immutable. The article has the reverse link.
    if observation.id != prior_id:
        observation.article_id = article.id
        observation.article_revision = article.revision


async def collect_issuer_feeds(
    session, *, tickers: list[str] | None = None, limit: int = 10, now: datetime | None = None
) -> dict:
    """Record immutable evidence and verified articles for the separate alert assessor."""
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
        started = perf_counter()
        try:
            async with session.begin_nested():
                source = await issuer_source(session, ticker)
            if poll_paused(source, now or datetime.now(UTC)):
                result[ticker] = {"waiting": 1}
                continue
            known_urls = set(await session.scalars(
                select(MarketObservation.provider_key)
                .where(
                    MarketObservation.source_identity == source_identity(source),
                    MarketObservation.source_id == source.id,
                    MarketObservation.public.is_(True),
                )
                .order_by(MarketObservation.observed_at.desc())
                .limit(2000)
            ))
            batch = await asyncio.to_thread(
                fetch_releases, ticker, limit=limit, now=now or datetime.now(UTC),
                known_urls=known_urls, page_after=(source.config or {}).get("issuer_page_after"),
                unseen_after=(source.config or {}).get("issuer_unseen_after"),
                page_checks=(source.config or {}).get("issuer_page_checks"),
            )
            observed = now or datetime.now(UTC)
            async with session.begin_nested():
                for item in batch["items"]:
                    await _capture_release(session, source, ticker, item, observed)
                skipped = batch.get("skipped", {})
                deferred = skipped.get("page_limit", 0)
                pending = batch.get("pending_pages", deferred)
                checks = batch.get("page_checks", {})
                missed = (
                    batch["page_errors"]
                    + skipped.get("missing_text", 0)
                    + skipped.get("invalid_entry", 0)
                    + skipped.get("conflicting_entries", 0)
                    + batch.get("unexamined_entries", 0)
                )
                config = dict(source.config or {})
                if batch.get("last_page_url"):
                    config["issuer_page_after"] = batch["last_page_url"]
                if batch.get("last_unseen_url"):
                    config["issuer_unseen_after"] = batch["last_unseen_url"]
                source.config = config | {
                    "issuer_page_checks": checks,
                    "issuer_pending_pages": pending,
                    "issuer_non_releases": skipped.get("non_release", 0),
                }
                source.last_fetched_at = observed
                if batch["items"]:
                    source.last_success_at = observed
                if missed:
                    # Preserve available items, but withhold the coverage watermark.
                    source.last_error = batch.get("page_error") or "incomplete_evidence"
                elif not batch["items"]:
                    source.last_error = "no_evidence"
                else:
                    if not pending:
                        through = min(
                            map(datetime.fromisoformat, checks.values()), default=observed
                        )
                        await mark_captured(session, source.id, through=through)
                    source.last_error = None
                record_poll(
                    source, "issuer", observed, duration_ms=int((perf_counter() - started) * 1000),
                    error=source.last_error, retry_at=batch.get("retry_at"),
                )
            result[ticker] = {
                "entries_examined": batch.get("entries_examined", len(batch["items"])),
                "observations_processed": len(batch["items"]),
                "unexamined_entries": batch.get("unexamined_entries", 0),
                "sampled_pages": batch["sampled_pages"],
                "page_errors": batch["page_errors"],
                "missed_releases": missed,
                "deferred_pages": deferred,
                "pending_pages": pending,
                "skipped": skipped,
            }
        except (OSError, ValueError) as exc:
            code = error_code(exc)
            if source is not None:
                observed = now or datetime.now(UTC)
                source.last_fetched_at = observed
                source.last_error = code
                record_poll(
                    source, "issuer", observed, duration_ms=int((perf_counter() - started) * 1000),
                    error=code, retry_at=retry_after(exc, observed),
                )
            result[ticker] = {"error": code}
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
