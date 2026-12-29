"""Admit reviewed, public V2 releases. Never poll, spend or send from this worker."""

import argparse
import asyncio
import re
import sys
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

from pydantic import Field
from sqlalchemy import Row, func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import Session

from news_agent.discovery import models as db
from news_agent.discovery.coverage import Contract, Policy, Roster
from news_agent.discovery.extraction import extract
from news_agent.discovery.ownership import acquire_lease
from news_agent.discovery.publication import revoke
from news_agent.discovery.writer import Document, capture, fingerprint, register
from news_agent.settings import Settings, get_settings
from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Source
from news_agent.v2.models import MarketObservation
from news_agent.v2.pilot_sources import ISSUER_FEEDS, issuer_release_url, issuer_source_ticker


class Enrollment(Contract):
    roster: Roster
    product: str = Field(pattern=r"^[\w][\w .+/-]{0,79}$")


def _ticker(issuer: Source | None, policy: Policy, now: datetime) -> str:
    ticker = issuer_source_ticker(issuer) if issuer else None
    if (
        not ticker
        or policy.source != ISSUER_FEEDS[ticker][0]
        or policy.issuer != ISSUER_FEEDS[ticker][2]
        or policy.host != urlsplit(policy.source).hostname
        or not policy.path.startswith(ISSUER_FEEDS[ticker][1])
        or not policy.allows(now, "fetch", "store", "index", "quote")
    ):
        raise PermissionError("Source is not admitted")
    return ticker


def enroll(session: Session, plan: Enrollment, now: datetime) -> None:
    """Operator-only, atomic registration. A new version never reuses old receipts."""
    roster = plan.roster
    if not 1 <= len(roster.sources) <= len(ISSUER_FEEDS):
        raise ValueError("Require a bounded set of primary feeds")
    register(session.connection(), roster, now)
    members = {c.issuer: c.ticker for c in roster.companies if c.status == "verified"}
    for policy in roster.sources:
        source = session.scalar(select(Source).where(Source.url == policy.source).with_for_update())
        if _ticker(source, policy, now) != members.get(policy.issuer):
            raise PermissionError("Issuer does not match the reviewed roster")
        session.execute(
            db.bindings.insert().values(
                policy=fingerprint(roster.version, policy.source),
                source_id=source.id,
                product=plan.product,
            )
        )


# A headline, URL or shared product cannot prove two orders are the same.
_ORDER = re.compile(
    r"\b(?i:order|contract)[ \t]+(?:#[ \t]*|(?i:ID)(?:[ \t]*:[ \t]*|[ \t]+)|"
    r"(?i:number)[ \t]+)([A-Z0-9]+(?:-[A-Z0-9]+)*)(?=\s|[.!?,]?(?:\s|$))"
)


def _document(row: Row, ticker: str, policy: Policy, product: str, now: datetime) -> Document | str:
    meta = row.metadata_json
    url = row.url
    if (
        not isinstance(meta, dict)
        or not url
        or not issuer_release_url(ticker, url)
        or not policy.admits(url, now)
        or row.provider_key != url
        or row.origin != policy.host
        or meta.get("release_id") != url
        or meta.get("issuer_id") != policy.issuer
        or meta.get("issuer_ticker") != ticker
        or meta.get("event_type") != "issuer_release"
        or any(
            meta.get(k, False) is not False
            for k in (
                "backfill",
                "discovery_only",
                "publication_time_recovered",
                "withdrawn",
            )
        )
        or meta.get("historical_partial") is not False
        or meta.get("partial_history") is not False
        or meta.get("publication_time_precision", "instant") != "instant"
        or not row.published_at
        or not policy.valid_from <= row.published_at <= row.observed_at <= now
    ):
        return "excluded"
    if not row.excerpt or len(row.excerpt) >= 8000:
        return "unresolved"
    lines = extract(row.excerpt, product=product, limit=policy.quote_limit)
    ids = _ORDER.findall(row.excerpt)
    if len(lines) != 1 or len(ids) != 1 or _ORDER.findall(lines[0].excerpt) != ids:
        return "unresolved"
    return Document(
        provider_key=url,
        commitment=ids[0],
        product=product,
        origin=row.origin,
        url=url,
        body=row.excerpt,
        published_at=row.published_at,
        observed_at=row.observed_at,
        legacy_id=row.id,
    )


def _batch(session: Session, version: str, key: str) -> dict[str, int]:
    # No network I/O. The transaction is the lease and releases on crash or rollback.
    session.execute(text("SET LOCAL lock_timeout = '2s'"))
    session.execute(text("SET LOCAL statement_timeout = '10s'"))
    if not session.scalar(text("SELECT pg_try_advisory_xact_lock(540144, 1)")):
        return {"busy": 1}
    now = session.scalar(select(func.clock_timestamp()))
    roster = session.execute(
        select(db.rosters.c.id, db.generations.c.known_at)
        .join(db.generations)
        .order_by(db.rosters.c.generation.desc())
        .limit(1)
    ).one()
    if roster.id != version:
        raise PermissionError("Stale capture worker")
    record = (
        session.execute(
            select(db.policies, db.bindings.c.source_id, db.bindings.c.product)
            .join(db.bindings)
            .where(db.policies.c.id == key, db.policies.c.roster == version)
        )
        .mappings()
        .one()
    )
    policy = Policy(**{k: record[k] for k in Policy.model_fields})
    source_id = record["source_id"]
    source = session.scalar(select(Source).where(Source.id == source_id).with_for_update(read=True))
    ticker = _ticker(source, policy, now)
    o = MarketObservation.__table__.c
    prior = db.receipts.c
    rows = session.execute(
        select(
            o.id,
            o.revision,
            o.url,
            o.provider_key,
            o.origin,
            o.metadata_json,
            o.excerpt,
            o.observed_at,
            o.published_at,
        )
        .where(
            o.public,
            o.source_id == source_id,
            o.source_identity == f"source:{source_id}",
            o.observed_at >= roster.known_at,
            o.observed_at <= now,
            ~select(prior.observation)
            .where(prior.policy == key, prior.observation == o.id)
            .exists(),
        )
        .order_by(o.observed_at, o.id)
        .limit(28)
    ).all()
    if not rows:
        return {}
    conn = session.connection()
    counts = Counter()
    certified = session.scalar(
        select(func.max(db.intervals.c.end_at)).where(
            db.intervals.c.policy == key, db.intervals.c.complete
        )
    )
    expected = (
        session.scalar(
            select(db.checkpoints.c.generation).where(
                db.checkpoints.c.policy == key, db.checkpoints.c.job == "poll"
            )
        )
        or 0
    )
    for row in rows:
        doc = _document(row, ticker, policy, record["product"], now)
        previous = session.execute(
            select(db.events.c.commitment)
            .join(db.passages)
            .join(db.evidence)
            .join(db.events)
            .where(db.articles.c.policy == key, db.articles.c.provider_key == row.provider_key)
            .order_by(db.articles.c.revision.desc())
            .limit(1)
        ).first()
        if row.revision > 1:
            predecessor = session.scalar(
                select(prior.status)
                .join_from(MarketObservation, db.receipts, prior.observation == o.id)
                .where(
                    prior.policy == key,
                    o.source_identity == f"source:{source_id}",
                    o.provider_key == row.provider_key,
                    o.revision == row.revision - 1,
                )
            )
            if not previous or predecessor not in {"admitted", "reprint", "duplicate"}:
                doc = "unresolved"
        if previous and isinstance(doc, Document) and previous.commitment != doc.commitment:
            doc = "unresolved"
        diagnostics = []
        # A receipt proves an arrival, never that the release inventory is complete.
        expected, statuses = capture(
            conn,
            policy.source,
            [doc] if isinstance(doc, Document) else [],
            # A late arrival reopens the affected window, not every certified prior day.
            start=min(certified or roster.known_at, row.observed_at),
            now=now,
            expected=expected,
            complete=False,
            shadow=diagnostics,
        )
        status = doc if isinstance(doc, str) else statuses[0]
        session.execute(
            db.receipts.insert().values(
                policy=key,
                observation=row.id,
                generation=expected,
                status=status,
            )
        )
        counts[status] += 1
        for diagnostic in diagnostics:
            counts["dedup_checked"] += 1
            counts["dedup_" + diagnostic.match.kind] += 1
            if diagnostic.match.fallback:
                counts["dedup_fallback"] += 1
            if diagnostic.truncated:
                counts["dedup_truncated"] += 1
        if previous and status in {"excluded", "unresolved"}:
            # A correction that cannot be linked safely must not leave old claims readable.
            revoke(conn, policy.source, now)
            counts["failed"] += 1
            break
    return dict(counts)


async def capture_cycle(factory: async_sessionmaker, settings: Settings) -> dict[str, int]:
    """Retry rolled-back batches on the next scheduler tick, never in a tight loop."""
    version = settings.discovery_capture_roster
    if not version or settings.discovery_mode == "off":
        return {"disabled": 1}
    if settings.discovery_mode != "capture" and settings.theme_discovery_mode != "off":
        raise ValueError("Legacy writer still enabled")
    async with factory() as session:
        keys = (
            await session.scalars(
                select(db.bindings.c.policy)
                .join(db.policies)
                .where(db.policies.c.roster == version)
                .order_by(db.bindings.c.policy)
            )
        ).all()
    if not 1 <= len(keys) <= len(ISSUER_FEEDS):
        raise PermissionError("No bounded capture enrollment")
    counts = Counter()
    for key in keys:
        try:
            async with asyncio.timeout(20), factory.begin() as session:
                if settings.discovery_mode == "capture":
                    if not await session.scalar(text("SELECT public.lock_legacy_capture()")):
                        raise PermissionError("Capture worker has been replaced")
                else:
                    await acquire_lease(
                        session,
                        expected_epoch=settings.discovery_writer_epoch,
                        discovery_mode=settings.discovery_mode,
                        legacy_mode=settings.theme_discovery_mode,
                    )
                result = await session.run_sync(_batch, version, key)
            counts.update(result)
        except Exception:
            # A failed source must not starve other issuers or expose SQL parameters.
            counts["failed"] += 1
    return dict(counts)


async def _register(plan: Enrollment) -> None:
    settings = get_settings()
    if settings.discovery_mode != "capture" or settings.discovery_capture_roster:
        raise ValueError("Pause the worker before enrollment")
    # An unknown corporate parent cannot establish independent issuer evidence.
    if any(c.status == "verified" and not c.parent for c in plan.roster.companies):
        raise ValueError("Explicit reviewed parent IDs required for issuer enrollment")
    if any(
        p.rights_ref.casefold() in {"fixture-only", "synthetic-only"} for p in plan.roster.sources
    ):
        raise PermissionError("Test rights cannot authorize enrollment")
    factory = create_session_factory(settings)
    try:
        async with factory.begin() as session:
            await session.run_sync(
                enroll, plan, await session.scalar(select(func.clock_timestamp()))
            )
    finally:
        await factory.kw["bind"].dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Register one reviewed enrollment from stdin")
    parser.add_argument("--enroll", action="store_true", required=True)
    parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(262145)
        if len(raw) > 262144:
            raise ValueError("Oversized enrollment")
        asyncio.run(_register(Enrollment.model_validate_json(raw)))
    except Exception:
        raise SystemExit("Discovery enrollment rejected") from None


if __name__ == "__main__":
    main()
