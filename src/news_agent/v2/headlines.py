"""Collect configured public headline leads without scoring or opening article links."""

import argparse
import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from time import perf_counter
from urllib.request import build_opener

import feedparser
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from news_agent.ingestion.errors import error_code, retry_after
from news_agent.ingestion.polling import poll_paused, record_poll
from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Source
from news_agent.v2.capture import _lock, capture_item, source_identity
from news_agent.v2.models import MarketObservation, SourceCursor
from news_agent.v2.pilot_sources import GAL, _fetch, _NoRedirect, matched_headlines
from news_agent.v2.universe import Name, Ticker

IDENTITY = "gdelt:discovery"
CONFIG = {"alert_enabled": False, "research_enabled": False, "pipeline_tier": "v2_discovery"}


class Member(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issuer_id: Name
    ticker: Ticker
    name: str = Field(min_length=1, max_length=255)
    aliases: list[Ticker] = Field(default_factory=list, max_length=32)
    news_names: list[Name] = Field(default_factory=list, max_length=32)


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    members: list[Member] = Field(min_length=1, max_length=149)

    def manifest(self) -> dict:
        members = sorted((m.model_dump() for m in self.members), key=lambda m: m["issuer_id"])
        digest = hashlib.sha256(json.dumps(members, sort_keys=True).encode()).hexdigest()
        return {"members": members, "scope_id": digest}

    @model_validator(mode="after")
    def identities(self):
        issuers, symbols, names = set(), set(), {}
        for member in self.members:
            if member.issuer_id in issuers:
                raise ValueError("Duplicate issuer")
            issuers.add(member.issuer_id)
            for symbol in (member.ticker, *member.aliases):
                if symbol in symbols:
                    raise ValueError("Ambiguous ticker or alias")
                symbols.add(symbol)
            for name in (member.name, *member.news_names):
                key = name.strip().casefold()
                if not key or names.get(key, member.issuer_id) != member.issuer_id:
                    raise ValueError("Ambiguous company name")
                names[key] = member.issuer_id
        return self


def valid_source(source: Source) -> bool:
    return bool(
        source.owner_user_id is None
        and source.enabled
        and source.provider == "gdelt_gal"
        and source.url == GAL
        and source.external_account == GAL
        and source.config == CONFIG
    )


async def configure_scope(session, raw: dict) -> dict:
    manifest = Scope.model_validate(raw).manifest()
    await _lock(session, IDENTITY)
    source = await session.scalar(select(Source).where(Source.url == GAL))
    if source is None:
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
    elif not valid_source(source):
        raise ValueError("Discovery source is disabled or conflicts with collector ownership")
    cursor = await session.get(SourceCursor, IDENTITY)
    if cursor is None:
        cursor = SourceCursor(source_identity=IDENTITY, cursor={})
        session.add(cursor)
    cursor.cursor = {**cursor.cursor, **manifest}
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


async def collect_headlines(factory, *, now: datetime | None = None) -> dict:
    injected_now = now
    now = now or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Collection cutoff requires timezone")
    async with factory.begin() as session:
        await _lock(session, IDENTITY)
        cursor = await session.get(SourceCursor, IDENTITY)
        if cursor is None:
            return {"configured": 0, "failed": 0}
        state = dict(cursor.cursor)
        scope = Scope.model_validate({"members": state.get("members")})
        source = await session.scalar(select(Source).where(Source.url == GAL))
        if source is None or not valid_source(source):
            return {"source_unavailable": 1, "failed": 1}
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
        saved = duplicates = matched = 0
        seen = set()
        for title, url, tickers in matched_headlines(entries, state["members"]):
            if url in seen or "\x00" in title or "\x00" in url:
                continue
            try:
                title.encode("utf-8")
                if len(url.encode("utf-8")) > 2048:
                    continue
            except UnicodeEncodeError:
                continue
            seen.add(url)
            matched += 1
            if matched > 250:
                break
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
            await capture_item(
                session,
                source,
                url=url,
                title=title,
                text="",
                published_at=None,
                observed_at=observed,
                eligible=False,
                metadata={
                    "tickers": tickers,
                    "discovery_only": True,
                    "scope_id": state["scope_id"],
                    "feed_time": stamp.isoformat(),
                },
            )
            saved += 1
        source.last_success_at, source.last_error = observed, None
        record_poll(
            source, "discovery", observed, duration_ms=int((perf_counter() - started) * 1000)
        )
        state["latest_feed_time"] = stamp.isoformat()
        cursor.cursor = state
        return {
            "configured_members": len(scope.members),
            "fetched": len(entries),
            "saved": saved,
            "duplicates": duplicates,
            "truncated": int(matched > 250),
            "failed": 0,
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
        else:
            result = await collect_headlines(factory)
        print(json.dumps(result, indent=2))
    finally:
        await factory.kw["bind"].dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--configure", type=Path)
    options.add_argument("--once", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(_main(args))
    except Exception:
        raise SystemExit(
            "Headline collection failed; inspect configuration and database access"
        ) from None


if __name__ == "__main__":
    main()
