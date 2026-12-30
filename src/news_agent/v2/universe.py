"""Validate a dated issuer roster before importing or activating it."""

import argparse
import asyncio
import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_serializer,
    field_validator,
    model_validator,
)
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from news_agent.research.extraction import sector_keywords_from_settings
from news_agent.settings import get_settings
from news_agent.storage.database import create_session_factory
from news_agent.storage.models import MarketEntity
from news_agent.v2.models import Theme, UniverseMember, UniverseVersion

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Ticker = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9.\-]{0,15}$")]
V2_UNIVERSE_SIZE = 500


class IssuerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issuer_id: Name
    ticker: Ticker
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    industry: Name
    market_cap: Decimal = Field(gt=0, max_digits=24, decimal_places=2, allow_inf_nan=False)
    aliases: list[Ticker] = Field(default_factory=list, max_length=32)
    valuation_date: date
    exchange: str = Field(pattern="^NASDAQ$")
    security_type: str = Field(pattern="^operating_company$")

    @field_serializer("market_cap", when_used="json")
    def serialize_cap(self, value: Decimal) -> str:
        return format(value, ".2f")

    @model_validator(mode="after")
    def normalize_aliases(self):
        self.aliases = sorted(set(self.aliases) - {self.ticker})
        return self


class UniverseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    list_version: Name
    effective_at: datetime
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
    currency: str = Field(pattern="^USD$")
    members: list[IssuerInput] = Field(min_length=V2_UNIVERSE_SIZE)

    @field_validator("effective_at")
    @classmethod
    def utc_date(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("effective_at must include a time zone")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def unique_identities(self):
        identities, aliases = set(), set()
        for member in self.members:
            if member.issuer_id in identities:
                raise ValueError("each issuer must occur once")
            identities.add(member.issuer_id)
            for alias in [member.ticker, *member.aliases]:
                if alias in aliases:
                    raise ValueError("ticker and alias ownership must be unambiguous")
                aliases.add(alias)
            if member.valuation_date > self.effective_at.date():
                raise ValueError("valuation_date cannot follow the effective date")
        self.members.sort(key=lambda member: (-member.market_cap, member.issuer_id))
        self.members = self.members[:V2_UNIVERSE_SIZE]
        return self

    def fingerprint(self) -> str:
        # Preserve the original fingerprint for existing top-500 versions.
        data = self.model_dump(mode="json", exclude_none=True)
        payload = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()


def preview_universe(
    roster: UniverseInput, previous: dict[str, tuple[str, str, tuple[str, ...]]]
) -> dict:
    """Show membership and alias changes without touching database state."""
    current = {
        row.issuer_id: (row.ticker, row.industry, tuple(row.aliases)) for row in roster.members
    }
    return {
        "list_version": roster.list_version,
        "effective_at": roster.effective_at.isoformat(),
        "count": len(current),
        "fingerprint": roster.fingerprint(),
        "added": sorted(current.keys() - previous.keys()),
        "removed": sorted(previous.keys() - current.keys()),
        "changed": sorted(
            key for key in current.keys() & previous.keys() if current[key] != previous[key]
        ),
    }


async def import_universe(
    session: AsyncSession,
    roster: UniverseInput,
    *,
    activate: bool = False,
    now: datetime | None = None,
) -> dict:
    """Caller owns the transaction. A version name cannot replace earlier evidence."""
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    await session.execute(text("SELECT pg_advisory_xact_lock(73820101)"))
    active = await session.scalar(select(UniverseVersion).where(UniverseVersion.active))
    previous = {}
    if active:
        rows = (
            await session.scalars(
                select(UniverseMember).where(UniverseMember.list_version == active.list_version)
            )
        ).all()
        previous = {row.issuer_id: (row.ticker, row.industry, tuple(row.aliases)) for row in rows}
    preview = preview_universe(roster, previous)
    existing = await session.get(UniverseVersion, roster.list_version)
    if existing and existing.fingerprint != roster.fingerprint():
        raise ValueError("list_version already exists with different data")
    if activate:
        if existing and existing.activated_at and not existing.active:
            raise ValueError("a previously activated version cannot be reactivated")
        if roster.effective_at > now:
            raise ValueError("cannot activate a future roster")
        if active and active.effective_at > roster.effective_at:
            raise ValueError("cannot replace the active roster with older membership")
    if not existing:
        session.add(
            UniverseVersion(
                list_version=roster.list_version,
                effective_at=roster.effective_at,
                imported_at=now,
                source=roster.source,
                currency=roster.currency,
                fingerprint=roster.fingerprint(),
                active=False,
            )
        )
        await session.flush()
        entities = (await session.execute(select(MarketEntity.id, MarketEntity.ticker))).all()
        by_ticker = {ticker: entity_id for entity_id, ticker in entities if ticker}
        session.add_all(
            [
                UniverseMember(
                    list_version=roster.list_version,
                    rank=rank,
                    issuer_id=member.issuer_id,
                    ticker=member.ticker,
                    name=member.name,
                    industry=member.industry,
                    market_cap=member.market_cap,
                    aliases=member.aliases,
                    valuation_date=member.valuation_date,
                    market_entity_id=by_ticker.get(member.ticker),
                )
                for rank, member in enumerate(roster.members, start=1)
            ]
        )
        await session.flush()
    if activate and (not active or active.list_version != roster.list_version):
        await session.execute(
            update(UniverseVersion).where(UniverseVersion.active).values(active=False)
        )
        await session.execute(
            update(UniverseVersion)
            .where(UniverseVersion.list_version == roster.list_version)
            .values(active=True, activated_at=now)
        )
    return {
        **preview,
        "created": existing is None,
        "active": activate or bool(existing and existing.active),
    }


async def universe_as_of(session: AsyncSession, cutoff: datetime) -> UniverseVersion | None:
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("cutoff must be timezone-aware")
    version = await session.scalar(
        select(UniverseVersion)
        .where(
            UniverseVersion.effective_at <= cutoff,
            UniverseVersion.imported_at <= cutoff,
            UniverseVersion.activated_at <= cutoff,
        )
        .order_by(
            UniverseVersion.activated_at.desc(),
            UniverseVersion.effective_at.desc(),
            UniverseVersion.list_version.desc(),
        )
        .limit(1)
    )
    # Check after ordering so retirement cannot reactivate an earlier roster.
    if version and version.retired_at is not None and cutoff >= version.retired_at:
        return None
    return version


async def members_as_of(session: AsyncSession, cutoff: datetime) -> list[UniverseMember]:
    version = await universe_as_of(session, cutoff)
    if version is None:
        return []
    return list(
        await session.scalars(
            select(UniverseMember)
            .where(UniverseMember.list_version == version.list_version)
            .order_by(UniverseMember.rank)
        )
    )


async def seed_themes(session: AsyncSession, *, now: datetime | None = None) -> int:
    """Seed configured topics as candidate definitions without inventing issuer links."""
    known_at = now or datetime.now(UTC)
    topics = sector_keywords_from_settings(get_settings())
    count = 0
    for name, aliases in sorted(topics.items()):
        result = await session.execute(
            insert(Theme)
            .values(
                id=name,
                version=1,
                name=name,
                definition=f"Configured topic: {name}",
                status="candidate",
                aliases=sorted(set(aliases)),
                known_at=known_at,
            )
            .on_conflict_do_nothing(index_elements=[Theme.id, Theme.version])
            .returning(Theme.id)
        )
        count += result.scalar_one_or_none() is not None
    return count


async def _run(args: argparse.Namespace) -> None:
    if args.seed_themes and not args.apply:
        raise ValueError("--seed-themes requires --apply")
    if args.activate and not args.apply:
        raise ValueError("--activate requires --apply")
    candidate = Path(args.file).read_bytes()
    if args.activate:
        from news_agent.v2.roster_review import review_roster

        if not args.review:
            raise ValueError("Activation requires a US domicile and valuation evidence manifest")
        report = review_roster(candidate, json.loads(Path(args.review).read_bytes()))
        if not report["ready_for_import"]:
            raise ValueError("Roster evidence review incomplete")
    roster = UniverseInput.model_validate_json(candidate)
    if not args.apply:
        previous = {}
        if args.previous:
            old = UniverseInput.model_validate_json(Path(args.previous).read_text())
            previous = {
                row.issuer_id: (row.ticker, row.industry, tuple(row.aliases)) for row in old.members
            }
        print(json.dumps(preview_universe(roster, previous), indent=2))
        return
    factory = create_session_factory()
    try:
        async with factory.begin() as session:
            result = await import_universe(session, roster, activate=args.activate)
            if args.seed_themes:
                result["themes_created"] = await seed_themes(session)
        print(json.dumps(result, indent=2))
    finally:
        await factory.kw["bind"].dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", help="Legacy V2 top-500 roster, independent of discovery")
    parser.add_argument("--review", help="Evidence manifest for the exact activation input")
    parser.add_argument("--previous", help="Previous JSON roster for an offline preview")
    parser.add_argument("--apply", action="store_true", help="Store the validated roster")
    parser.add_argument(
        "--activate", action="store_true", help="Select this version for new research"
    )
    parser.add_argument(
        "--seed-themes", action="store_true", help="Seed configured candidate topics"
    )
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
