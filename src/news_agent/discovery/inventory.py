"""Certify one independently reviewed release inventory. No fetches, model calls or sends."""

import argparse
import asyncio
import json
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Self
from urllib.parse import urlsplit

from pydantic import AwareDatetime, Field, StrictBool, model_validator
from sqlalchemy import Connection, func, select, text

from news_agent.discovery import models as db
from news_agent.discovery.coverage import Contract, matches_source_url
from news_agent.discovery.ownership import acquire_lease
from news_agent.discovery.runtime import _ticker
from news_agent.discovery.writer import _policy, lock, publish
from news_agent.settings import get_settings
from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Source
from news_agent.v2.models import MarketObservation


class Edition(Contract):
    provider_key: str = Field(max_length=2000)
    revision: int = Field(ge=1, strict=True)
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class Inventory(Contract):
    roster: str = Field(max_length=128)
    source: str = Field(max_length=2000)
    archive_url: str = Field(max_length=2000)
    review_ref: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._/-]{0,199}$")
    independent_complete: StrictBool
    start: AwareDatetime
    end: AwareDatetime
    reviewed_at: AwareDatetime
    editions: tuple[Edition, ...] = Field(max_length=500)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if not self.independent_complete:
            raise ValueError("Incomplete independent review")
        if not self.start < self.end <= self.reviewed_at:
            raise ValueError("Inventory dates are out of order")
        if self.end - self.start > timedelta(days=31):
            raise ValueError("Inventory exceeds bounded review period")
        if len({(e.provider_key, e.revision) for e in self.editions}) != len(self.editions):
            raise ValueError("Duplicate inventory revision")
        if self.archive_url == self.source:
            raise ValueError("Independent archive required")
        return self


def reconcile(conn: Connection, inventory: Inventory, now: datetime) -> dict:
    """Caller owns the transaction and writer lease. The CLI supplies database time.

    The reviewed manifest is an operator assertion based on a separate complete
    publisher inventory. Copying feed rows into this input cannot prove completeness.
    """
    owner = conn.execute(
        text("SELECT owner,epoch FROM discovery_theme_writer WHERE id=1 FOR SHARE")
    ).one()
    if owner.owner == "paused" or (
        owner.owner == "discovery"
        and conn.scalar(text("SELECT current_setting('hello_stock.theme_writer_epoch', true)"))
        != str(owner.epoch)
    ):
        raise PermissionError("Inactive inventory writer")
    lock(conn)
    latest_known = conn.scalar(select(func.max(db.generations.c.known_at)))
    if (
        now.utcoffset() is None
        or inventory.reviewed_at > now
        or latest_known is not None
        and now < latest_known
    ):
        raise ValueError("Future inventory")
    roster = conn.execute(
        select(db.rosters.c.id, db.rosters.c.effective, db.generations.c.known_at)
        .join(db.generations)
        .order_by(db.rosters.c.generation.desc())
        .limit(1)
    ).one()
    if roster.id != inventory.roster or inventory.start < max(roster.effective, roster.known_at):
        raise ValueError("Inventory precedes current enrollment")
    key, policy = _policy(conn, inventory.source, now)
    member = conn.execute(
        select(db.members.c.status, db.members.c.ticker).where(
            db.members.c.roster == roster.id, db.members.c.issuer == policy.issuer
        )
    ).one_or_none()
    if (
        member is None
        or member.status != "verified"
        or not policy.allows(now, "fetch", "store", "index", "quote")
        or inventory.start < policy.valid_from
        or not matches_source_url(inventory.archive_url, policy.host, "/")
        or urlsplit(inventory.archive_url).path == urlsplit(inventory.source).path
    ):
        raise PermissionError("Inventory lacks current source rights or independent archive")
    bound = conn.execute(
        select(Source.__table__)
        .select_from(db.bindings)
        .outerjoin(Source, Source.id == db.bindings.c.source_id)
        .where(db.bindings.c.policy == key)
    ).one_or_none()
    if bound and _ticker(SimpleNamespace(**bound._mapping), policy, now) != member.ticker:
        raise PermissionError("Capture source is unavailable or reassigned")
    editions = conn.execute(
        select(db.articles.c.provider_key, db.articles.c.revision, db.articles.c.fingerprint)
        .join(db.generations)
        .where(
            db.articles.c.policy == key,
            ~db.articles.c.imported,
            db.articles.c.observed_at >= inventory.start,
            db.articles.c.observed_at < inventory.end,
            db.generations.c.known_at <= now,
        )
        .limit(501)
    ).all()
    observed = {(r.provider_key, r.revision): r.fingerprint for r in editions}
    expected = {(r.provider_key, r.revision): r.fingerprint for r in inventory.editions}
    pending = conn.scalar(
        select(func.count())
        .select_from(MarketObservation)
        .join(db.bindings, db.bindings.c.source_id == MarketObservation.source_id)
        .outerjoin(
            db.receipts,
            (db.receipts.c.policy == key) & (db.receipts.c.observation == MarketObservation.id),
        )
        .where(
            db.bindings.c.policy == key,
            MarketObservation.public,
            MarketObservation.observed_at >= inventory.start,
            MarketObservation.observed_at < inventory.end,
            (db.receipts.c.status.is_(None))
            | (~db.receipts.c.status.in_(("admitted", "reprint", "duplicate"))),
        )
    )
    result = dict(
        missing=len(expected.keys() - observed.keys()),
        unexpected=len(observed.keys() - expected.keys()),
        changed=sum(expected[k] != observed[k] for k in expected.keys() & observed.keys()),
        pending=pending,
    )
    complete = not any(result.values()) and len(editions) <= 500
    reason = json.dumps(
        {"inventory": inventory.model_dump(mode="json"), "result": result},
        sort_keys=True,
        separators=(",", ":"),
    )
    prior = conn.execute(
        select(db.intervals.c.generation, db.intervals.c.reason)
        .where(db.intervals.c.policy == key)
        .order_by(db.intervals.c.generation.desc())
        .limit(1)
    ).first()
    repeated = prior is not None and prior.reason == reason
    generation = prior.generation if repeated else publish(conn, now, "inventory")
    if not repeated:
        conn.execute(
            db.intervals.insert().values(
                policy=key,
                generation=generation,
                start_at=inventory.start,
                end_at=inventory.end,
                complete=complete,
                reason=reason,
            )
        )
    return {"status": "matched" if complete else "gap", "generation": generation, **result}


async def _run(inventory: Inventory) -> dict:
    settings = get_settings()
    if settings.discovery_capture_roster != inventory.roster:
        raise ValueError("Inventory must match the active capture roster")
    factory = create_session_factory(settings)
    try:
        async with factory.begin() as session:
            if settings.discovery_mode == "capture":
                if not await session.scalar(text("SELECT public.lock_legacy_capture()")):
                    raise PermissionError("Capture writer has been replaced")
            else:
                await acquire_lease(
                    session,
                    expected_epoch=settings.discovery_writer_epoch,
                    discovery_mode=settings.discovery_mode,
                    legacy_mode=settings.theme_discovery_mode,
                )
            now = await session.scalar(select(func.clock_timestamp()))
            return await session.run_sync(lambda sync: reconcile(sync.connection(), inventory, now))
    finally:
        await factory.kw["bind"].dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reconcile", action="store_true", required=True)
    parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(262145)
        if len(raw) > 262144:
            raise ValueError("Inventory too large")
        result = asyncio.run(_run(Inventory.model_validate_json(raw)))
    except Exception:
        raise SystemExit("Inventory rejected") from None
    print(json.dumps(result))
    if result["status"] != "matched":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
