"""Operator-only evidence search and explicit versioned theme review."""

import argparse
import asyncio
import json
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from news_agent.settings import get_settings
from news_agent.storage.database import create_session_factory
from news_agent.storage.queries import distinct_on
from news_agent.v2.capture import _lock
from news_agent.v2.discovery import evidence_query, hybrid_search
from news_agent.v2.models import (
    EventEvidence,
    EventRevision,
    MarketObservation,
    Theme,
    ThemeCompany,
    ThemeEvent,
)
from news_agent.v2.universe import members_as_of


async def search(
    session: AsyncSession, query: str, seed: int | None, cutoff: datetime
) -> list[dict]:
    anchor = None
    if seed is not None:
        anchor = await session.scalar(
            evidence_query(cutoff).where(
                MarketObservation.id == seed,
                MarketObservation.embedding.is_not(None),
                MarketObservation.metadata_json["embedding_at"].as_string() <= cutoff.isoformat(),
            )
        )
        if anchor is None:
            raise ValueError("Seed must be a visible, dated observation with a stored vector")
    matches = await hybrid_search(
        session,
        query,
        cutoff=cutoff,
        embedding=anchor.embedding if anchor else None,
        model=anchor.embedding_model if anchor else None,
        limit=20,
    )
    return [
        {
            "observation": row.id,
            "title": row.title,
            "url": row.url,
            "published_at": row.published_at.isoformat(),
            "has_vector": row.embedding is not None,
            "historical": bool(row.metadata_json.get("historical_partial")),
        }
        for row in matches
    ]


async def review(
    session: AsyncSession,
    theme_id: str,
    version: int,
    observations: list[int],
    *,
    exposure: dict[int, str],
    now: datetime,
) -> dict:
    """Create one approved version. An updated review replaces the full evidence set."""
    if not 1 <= len(observations) <= 50 or len(set(observations)) != len(observations):
        raise ValueError("Review between 1 and 50 distinct observations")
    if not set(exposure).issubset(observations):
        raise ValueError("Every exposure needs a reviewed observation")
    settings = get_settings()
    settings.require_legacy_theme_writer()
    await _lock(session, "review:" + theme_id)
    settings.require_legacy_theme_writer()
    prior = await session.scalar(
        select(Theme).where(Theme.id == theme_id).order_by(Theme.version.desc()).limit(1)
    )
    if prior is None or prior.version != version or prior.known_at > now:
        raise ValueError("Review the latest available version first")
    members = {row.issuer_id for row in await members_as_of(session, now)}
    if not set(exposure.values()).issubset(members):
        raise ValueError("Exposures require a current roster issuer")
    rows = list(
        await session.scalars(
            evidence_query(now).where(
                MarketObservation.id.in_(observations),
                MarketObservation.metadata_json["historical_partial"].as_boolean().is_not(True),
            )
        )
    )
    if len(rows) != len(observations):
        raise ValueError("Only current, dated, public, live evidence can support a theme")
    latest = (
        distinct_on(select(EventRevision.id), EventRevision.event_key)
        .where(EventRevision.known_at <= now)
        .order_by(EventRevision.event_key, EventRevision.revision.desc())
    )
    links = (
        await session.execute(
            select(EventEvidence.observation_id, EventRevision.id)
            .join(EventRevision, EventEvidence.event_revision_id == EventRevision.id)
            .where(
                EventEvidence.observation_id.in_(observations),
                EventEvidence.relationship == "supports",
                EventRevision.id.in_(latest),
                EventRevision.status == "active",
                EventRevision.payload["historical_partial"].as_boolean().is_not(True),
            )
        )
    ).all()
    if (
        len(links) != len(rows)
        or len({e for _, e in links}) != len(rows)
        or len({o for o, _ in links}) != len(rows)
    ):
        raise ValueError("Select one supporting observation per distinct current event")
    theme = Theme(
        id=theme_id,
        version=version + 1,
        name=prior.name,
        definition=prior.definition,
        parent_id=prior.parent_id,
        aliases=prior.aliases,
        status="active",
        known_at=now,
    )
    session.add(theme)
    await session.flush()
    titles = {row.id: row.title for row in rows}
    for observation, event in links:
        session.add(
            ThemeEvent(
                theme_id=theme.id,
                theme_version=theme.version,
                event_revision_id=event,
                observation_id=observation,
                passage=titles[observation],
            )
        )
        if observation in exposure:
            session.add(
                ThemeCompany(
                    theme_id=theme.id,
                    theme_version=theme.version,
                    observation_id=observation,
                    issuer_id=exposure[observation],
                    role="reviewed exposure",
                    valid_from=now,
                )
            )
    settings.require_legacy_theme_writer()
    return {
        "theme": theme.id,
        "version": theme.version,
        "events": len(links),
        "exposures": len(exposure),
    }


async def run(args: argparse.Namespace):
    factory = create_session_factory()
    try:
        async with factory.begin() as session:
            now = datetime.now(UTC)
            if args.command == "approve":
                exposures = {}
                for key in args.exposure:
                    raw, issuer = key.split("=", 1)
                    if int(raw) in exposures:
                        raise ValueError("Duplicate exposure for this observation")
                    exposures[int(raw)] = issuer
                return await review(
                    session,
                    args.theme_id,
                    args.version,
                    args.observations,
                    exposure=exposures,
                    now=now,
                )
            await session.execute(text("SET TRANSACTION READ ONLY"))
            if args.command == "search":
                return await search(session, args.query, args.seed, now)
            latest = distinct_on(select(Theme), Theme.id).order_by(Theme.id, Theme.version.desc())
            return [
                {"id": t.id, "version": t.version, "status": t.status, "name": t.name}
                for t in await session.scalars(latest)
            ]
    finally:
        await factory.kw["bind"].dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    query = sub.add_parser("search")
    query.add_argument("query")
    query.add_argument("--seed", type=int, help="Visible observation ID for vector similarity")
    approve = sub.add_parser("approve")
    approve.add_argument("theme_id")
    approve.add_argument("version", type=int)
    approve.add_argument("observations", type=int, nargs="+")
    approve.add_argument("--exposure", action="append", default=[], metavar="OBSERVATION=ISSUER")
    print(json.dumps(asyncio.run(run(parser.parse_args())), indent=2))


if __name__ == "__main__":
    main()
