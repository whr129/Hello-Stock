"""Collect public leads and stage reading priorities without contacting models or publishers."""

import argparse
import asyncio
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit
from urllib.request import build_opener

import feedparser
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from news_agent.ingestion.cleaning import canonical_article_url, clean_article_text
from news_agent.ingestion.errors import error_code, retry_after
from news_agent.ingestion.polling import poll_paused, record_poll
from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Source
from news_agent.v2.capture import _lock, capture_item, source_identity
from news_agent.v2.feed_catalog import GAL, _fetch, _NoRedirect, matched_headlines
from news_agent.v2.models import MarketObservation, SourceCursor
from news_agent.v2.registry import DEFAULT_REGISTRY, Registry, load_registry, save_registry

IDENTITY = "gdelt:discovery"
CONFIG = {"alert_enabled": False, "research_enabled": False, "pipeline_tier": "v2_discovery"}


def valid_source(source: Source) -> bool:
    return bool(
        source.owner_user_id is None
        and source.enabled
        and source.provider == "gdelt_gal"
        and source.url == GAL
        and source.external_account == GAL
        and source.config == CONFIG
    )


async def _load_or_seed(session: AsyncSession, cursor: SourceCursor | None) -> Registry | None:
    # Never substitute defaults for a missing list behind existing headline receipts.
    registry = await load_registry(session)
    if registry is None and cursor is None:
        registry = Registry.model_validate_json(DEFAULT_REGISTRY.read_bytes())
        await save_registry(session, registry)
    return registry


async def initialize_registry(factory: async_sessionmaker[AsyncSession]) -> None:
    """Make identities available before Telegram or issuer capture starts, without polling."""
    async with factory.begin() as session:
        # A restart with an existing list need not wait for a network poll holding the lock.
        if await load_registry(session) is not None:
            return
        await _lock(session, IDENTITY)
        cursor = await session.get(SourceCursor, IDENTITY)
        await _load_or_seed(session, cursor)


async def _headline_source(session: AsyncSession, *, create: bool) -> Source | None:
    source = await session.scalar(select(Source).where(Source.url == GAL))
    if source is None and create:
        source = Source(
            name="GDELT public headline discovery",
            url=GAL,
            external_account=GAL,
            provider="gdelt_gal",
            enabled=True,
            category="markets",
            fetch_mode="manual",
            config=dict(CONFIG),
        )
        session.add(source)
        await session.flush()
    return source if source and valid_source(source) else None


async def configure_scope(session, raw: dict) -> dict:
    registry = Registry.model_validate(raw)
    manifest = registry.manifest()
    await _lock(session, IDENTITY)
    if await _headline_source(session, create=True) is None:
        raise ValueError("Discovery source is disabled or conflicts with collector ownership")
    cursor = await session.get(SourceCursor, IDENTITY)
    if cursor is None:
        cursor = SourceCursor(source_identity=IDENTITY, cursor={})
        session.add(cursor)
    await save_registry(session, registry)
    cursor.cursor = {**cursor.cursor, "scope_id": manifest["scope_id"]}
    await session.flush()
    return {"configured_members": len(manifest["members"]), "scope_id": manifest["scope_id"]}


def fetch_headlines():
    feed = feedparser.parse(_fetch(build_opener(_NoRedirect), GAL, 12_000_000))
    if feed.bozo or not feed.version or not feed.entries or len(feed.entries) > 20_000:
        raise ValueError("Invalid headline feed")
    stamp = parsedate_to_datetime(feed.feed.get("updated", ""))
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Feed time lacks timezone")
    return stamp.astimezone(UTC), feed.entries


def timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("Cursor timestamp lacks timezone")
    return stamp.astimezone(UTC)


def clean_headlines(entries: list[dict], members: list[dict]) -> tuple[list[dict], int, int]:
    """Hold conflicting titles because a GDELT window is not an article revision clock."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        title, raw_url = entry.get("title"), entry.get("link")
        if not isinstance(title, str) or not isinstance(raw_url, str) or len(raw_url) > 2048:
            continue
        try:
            parsed = urlsplit(raw_url)
            if parsed.scheme != "https" or parsed.port not in (None, 443):
                continue
            url = canonical_article_url(raw_url)
            title = clean_article_text(title[:4096])
            if len(title) > 512:
                title = title[:511] + "…"
            if not url or not title or len(url.encode("utf-8")) > 2048:
                continue
            title.encode("utf-8")
        except (ValueError, UnicodeError):
            continue
        grouped[url].append({"title": title, "link": url, "original_url": raw_url})
    cleaned, duplicates, held = [], 0, []
    for rows in grouped.values():
        if len({row["title"] for row in rows}) > 1:
            held.extend(rows)
            continue
        duplicates += len(rows) - 1
        cleaned.append(min(rows, key=lambda row: row["original_url"]))
    # An unrelated conflict in the world feed cannot block this registry's coverage.
    conflicts = {url for _, url, _ in matched_headlines(held, members)} if held else set()
    return cleaned, duplicates, len(conflicts)


async def collect_headlines(factory, *, now: datetime | None = None) -> dict:
    injected_now = now
    now = now or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Collection cutoff requires timezone")
    async with factory.begin() as session:
        await _lock(session, IDENTITY)
        cursor = await session.get(SourceCursor, IDENTITY)
        scope = await _load_or_seed(session, cursor)
        if scope is None:
            return {"registry_mismatch": 1, "failed": 1}
        manifest = scope.manifest()
        if cursor is not None and cursor.cursor.get("scope_id") != manifest["scope_id"]:
            return {"registry_mismatch": 1, "failed": 1}
        source = await _headline_source(session, create=cursor is None)
        if source is None:
            return {"source_unavailable": 1, "failed": 1}
        if cursor is None:
            cursor = SourceCursor(
                source_identity=IDENTITY, cursor={"scope_id": manifest["scope_id"]}
            )
            session.add(cursor)
        state = dict(cursor.cursor)
        next_poll = timestamp(state.get("next_poll_at"))
        if (next_poll and next_poll > now) or poll_paused(source, now):
            return {"waiting": 1, "configured_members": len(scope.members), "failed": 0}
        state["next_poll_at"] = (now + timedelta(minutes=15)).isoformat()
        source.last_fetched_at = now
        started = perf_counter()
        try:
            stamp, entries = await asyncio.to_thread(fetch_headlines)
            observed = injected_now or datetime.now(UTC)
            if not timedelta(0) <= observed - stamp <= timedelta(minutes=30):
                raise ValueError("Stale or future feed time")
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            observed = injected_now or datetime.now(UTC)
            code = error_code(exc)
            source.last_error = code
            minimum = {"http_401": 1440, "http_403": 1440, "http_429": 60}.get(code, 15)
            record_poll(
                source,
                "discovery",
                observed,
                duration_ms=int((perf_counter() - started) * 1000),
                error=code,
                retry_at=max(
                    observed + timedelta(minutes=minimum),
                    retry_after(exc, observed) or observed,
                ),
            )
            state["next_poll_at"] = source.poll_health["retry_at"]
            cursor.cursor = state
            return {"failed": 1, "configured_members": len(scope.members)}
        prior_stamp = timestamp(state.get("latest_feed_time"))
        if prior_stamp and stamp <= prior_stamp:
            cursor.cursor = state
            return {"repeated_window": 1, "failed": 0}
        cleaned, feed_duplicates, conflicts = clean_headlines(entries, manifest["members"])
        originals = {row["link"]: row["original_url"] for row in cleaned}
        story_batch = []
        fresh = []
        duplicates = 0
        for title, url, tickers in matched_headlines(cleaned, manifest["members"]):
            prior = await session.scalar(
                select(MarketObservation)
                .where(
                    MarketObservation.source_identity == source_identity(source),
                    MarketObservation.provider_key == url,
                )
                .order_by(MarketObservation.revision.desc())
                .limit(1)
            )
            if (
                prior is not None
                and prior.title == title
                and prior.metadata_json.get("tickers") == tickers
                and prior.metadata_json.get("scope_id") == state["scope_id"]
            ):
                duplicates += 1
                continue
            receipt = await capture_item(
                session,
                source,
                url=url,
                title=title,
                text="",
                published_at=None,
                observed_at=observed,
                eligible=False,
                story_batch=story_batch,
                metadata={
                    "tickers": tickers,
                    "discovery_only": True,
                    "scope_id": state["scope_id"],
                    "feed_time": stamp.isoformat(),
                    "original_url": originals[url],
                },
            )
            if receipt is not None and receipt is not prior:
                fresh.append(receipt)
            else:
                duplicates += 1
        if story_batch:
            from news_agent.v2.discovery import group_captured

            await group_captured(session, story_batch)
        if fresh:
            from news_agent.v2.headline_review import stage_openings

            await stage_openings(session, fresh, scope)
        if not conflicts:
            source.last_success_at = observed
        source.last_error = "conflicting_entries" if conflicts else None
        record_poll(
            source, "discovery", observed, duration_ms=int((perf_counter() - started) * 1000),
            error=source.last_error,
        )
        if not conflicts:
            state["latest_feed_time"] = stamp.isoformat()
        cursor.cursor = state
        return {
            "configured_members": len(scope.members),
            "fetched": len(entries),
            "saved": len(fresh),
            "duplicates": duplicates,
            "feed_duplicates": feed_duplicates,
            "conflicting_entries": conflicts,
            "truncated": 0,
            "failed": int(bool(conflicts)),
        }


async def _main(args):
    factory = create_session_factory()
    try:
        if args.configure:
            raw = args.configure.read_bytes()
            if len(raw) > 1_000_000:
                raise ValueError("Scope exceeds 1 MB")
            async with factory.begin() as session:
                result = await configure_scope(session, json.loads(raw))
        elif args.article_events or args.event_groups:
            from news_agent.settings import get_settings
            from news_agent.v2.article_reading import recent_events

            async with factory() as session:
                result = await recent_events(session, get_settings(), grouped=args.event_groups)
        elif args.reading_queue:
            from news_agent.v2.headline_review import reading_queue

            async with factory() as session:
                result = await reading_queue(session)
        else:
            result = await collect_headlines(factory)
        print(json.dumps(result, indent=2))
    finally:
        await factory.kw["bind"].dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--configure", type=Path)
    options.add_argument(
        "--configure-defaults",
        dest="configure",
        action="store_const",
        const=DEFAULT_REGISTRY,
        help="Replace the current list with the bundled 100 companies",
    )
    options.add_argument("--once", action="store_true")
    options.add_argument("--reading-queue", action="store_true")
    options.add_argument("--article-events", action="store_true")
    options.add_argument("--event-groups", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(_main(args))
    except Exception:
        raise SystemExit(
            "Headline collection failed; inspect configuration and database access"
        ) from None


if __name__ == "__main__":
    main()
