"""Prioritize new GDELT leads locally, then replace that fallback with one paid decision."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

from pydantic import AwareDatetime, Field, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from news_agent.bot.public_evidence import display_evidence
from news_agent.discovery.budget import ProviderBudget, reserve_provider, settle_provider
from news_agent.discovery.coverage import Contract, Policy
from news_agent.discovery.proposal_contracts import decode
from news_agent.discovery.provider import ProviderLaunch, send_request
from news_agent.discovery.ranking_c import RankingLaunch
from news_agent.ingestion.dedupe import REWRITE_WINDOW, normalize_title
from news_agent.settings import Settings
from news_agent.v2.capture import source_identity
from news_agent.v2.discovery import _latest_public
from news_agent.v2.headlines import IDENTITY, _headline_source
from news_agent.v2.importance import (
    assessment,
    probability,
    reading_shortlist,
    reservation,
    usage_cost,
)
from news_agent.v2.models import MarketObservation as Observation
from news_agent.v2.models import SourceCursor
from news_agent.v2.pool import _origin, attributed_leads, reading_group
from news_agent.v2.registry import Registry, load_registry
from news_agent.v2.scoring import input_digest


class HeadlineLaunch(Contract):
    approved: StrictBool
    database: str
    monthly_usd: Decimal = Field(gt=0, le=5)
    scope_id: str
    policy: Policy
    pricing_expires: AwareDatetime


async def stage_openings(
    session: AsyncSession, fresh: list[Observation], registry: Registry
) -> None:
    """The collector lock serializes polls. Keep one reading slot per story across polls."""
    scope = registry.manifest()["scope_id"]
    rows = {row.id: row for row in fresh if not row.metadata_json.get("story_root_id")}
    leads = attributed_leads(
        [
            dict(
                id=row.id,
                revision=row.revision,
                title=row.title,
                url=row.url,
                observed_at=row.observed_at,
                tickers=row.metadata_json["tickers"],
                scope_id=scope,
            )
            for row in rows.values()
            if (display := display_evidence(row.title, row.url or "")) and display[0] == row.title
        ],
        registry.members,
    )
    if not leads:
        return
    at = fresh[0].observed_at
    opening = Observation.metadata_json["opening"]
    prior = await session.execute(
        _latest_public(at)
        .where(
            Observation.source_id == fresh[0].source_id,
            Observation.observed_at >= at - REWRITE_WINDOW,
            opening["group"].as_string().is_not(None),
        )
        .with_only_columns(opening["group"].as_string(), Observation.observed_at)
        .order_by(Observation.observed_at)
    )
    seen = dict(prior.all())
    for lead in sorted(leads, key=lambda r: _origin(r)[0], reverse=True):
        row = rows[lead["id"]]
        hints = lead["tickers"]
        review = dict(
            digest=input_digest(dict(scope=scope, title=row.title, tickers=hints)),
            tickers=hints,
            method="local",
            assessed_at=at.isoformat(),
            selected=bool(reading_shortlist([lead])),
        )
        if row.revision == 1:
            key, window = reading_group(lead) or (
                (normalize_title(row.title), tuple(sorted(hints)), scope),
                REWRITE_WINDOW,
            )
            group = input_digest({"key": key})
            if group in seen and at - seen[group] <= window:
                continue
            seen[group] = at
            review["group"] = group
        row.metadata_json = {**row.metadata_json, "opening": review}


async def _current(session: AsyncSession, now: datetime, scope: str | None = None):
    source = await _headline_source(session, create=False)
    cursor = await session.get(SourceCursor, IDENTITY)
    registry = await load_registry(session)
    if not source or not cursor or not registry:
        return None
    current = registry.manifest()["scope_id"]
    if cursor.cursor.get("scope_id") != current or (scope and scope != current):
        return None
    meta = Observation.metadata_json
    return _latest_public(now).where(
        Observation.source_id == source.id,
        Observation.source_identity == source_identity(source),
        Observation.observed_at >= now - REWRITE_WINDOW,
        Observation.eligible.is_(False),
        Observation.published_at.is_(None),
        Observation.article_id.is_(None),
        Observation.excerpt.is_(None),
        Observation.provider_key == Observation.url,
        meta["discovery_only"].as_boolean().is_(True),
        meta["scope_id"].as_string() == current,
    )


async def reading_queue(session: AsyncSession) -> list[dict]:
    """Inspect recent selected links without opening any article or calling a model."""
    query = await _current(session, datetime.now(UTC))
    if query is None:
        return []
    rows = await session.scalars(
        query.where(Observation.metadata_json["opening"]["selected"].as_boolean().is_(True))
        .order_by(Observation.observed_at.desc(), Observation.id.desc())
        .limit(50)
    )
    return [
        dict(id=row.id, title=display[0], url=display[1], priority=row.metadata_json["opening"])
        for row in rows
        if (display := display_evidence(row.title, row.url or ""))
    ]


async def _authorized(session: AsyncSession, launch: HeadlineLaunch, oid: int, now: datetime):
    query = await _current(session, now, launch.scope_id)
    if query is None or now >= launch.pricing_expires:
        return None
    row = await session.scalar(query.where(Observation.id == oid).with_for_update(of=Observation))
    if row is None or row.observed_at < launch.policy.valid_from:
        return None
    opening = row.metadata_json.get("opening", {})
    if opening.get("method") != "local" or "reason" in opening:
        return None
    try:
        packet = assessment(
            row.title,
            opening.get("tickers", []),
            scope=launch.scope_id,
            reviewed={str(opening.get("digest", ""))},
            policy=launch.policy,
            at=now,
        )
    except PermissionError:
        row.metadata_json = {**row.metadata_json, "opening": dict(opening, reason="denied")}
        return None
    return row, packet


async def review_cycle(factory: async_sessionmaker, settings: Settings) -> dict[str, int]:
    """Each reservation commits before I/O. Failed attempts retain the local priority."""
    if not settings.headline_review_launch_json or not settings.openai_api_key.strip():
        return {"disabled": 1}
    try:
        launch = HeadlineLaunch.model_validate_json(settings.headline_review_launch_json)
        for config, contract in (
            (settings.discovery_approval_launch_json, ProviderLaunch),
            (settings.discovery_ranking_launch_json, RankingLaunch),
        ):
            if config:
                other = contract.model_validate_json(config)
                if other.approved and (other.database, other.monthly_usd) != (
                    launch.database,
                    launch.monthly_usd,
                ):
                    return {"budget_mismatch": 1, "failed": 1}
    except ValueError:
        return {"invalid_launch": 1, "failed": 1}
    now = datetime.now(UTC)
    if (
        not launch.approved
        or now >= launch.pricing_expires
        or not launch.policy.allows(now, "fetch", "store", "model", "quote")
    ):
        return {"disabled": 1}
    budget = ProviderBudget("production", launch.monthly_usd, launch.approved, launch.database)
    async with factory() as session:
        query = await _current(session, now, launch.scope_id)
        if query is None:
            return {"inactive_scope": 1}
        opening = Observation.metadata_json["opening"]
        ids = list(
            await session.scalars(
                query.where(
                    Observation.observed_at >= launch.policy.valid_from,
                    opening["method"].as_string() == "local",
                    opening["reason"].as_string().is_(None),
                )
                .with_only_columns(Observation.id)
                .order_by(Observation.id)
            )
        )
    counts = {"scored": 0, "fallback": 0, "failed": 0}
    for oid in ids:
        async with factory.begin() as session:
            now = datetime.now(UTC)
            authorized = await _authorized(session, launch, oid, now)
            if not authorized:
                counts["fallback"] += 1
                continue
            _, request = authorized
            permissions = input_digest(
                dict(observation=oid, scope=launch.scope_id, rights=launch.policy.rights_ref)
            )
            attempt = reservation(request, permissions)
            status = await reserve_provider(session, budget, attempt, worker="production", now=now)
            if status == "duplicate":
                continue
            if status != "reserved":
                counts[status] = 1
                if status not in {"limit", "required_only"}:
                    counts["failed"] = 1
                break
        actual = score = None
        reason = "unavailable"
        try:
            async with asyncio.timeout(15):
                payload = decode(await send_request(settings.openai_api_key, request))
            actual = usage_cost(payload)
            try:
                score = probability(payload)
            except ValueError as error:
                reason = str(error)
        except Exception:
            # Never persist transport exceptions, keys or provider content.
            pass
        finally:
            async with factory.begin() as session:
                status = await settle_provider(session, budget, attempt, actual=actual)
        async with factory.begin() as session:
            at = datetime.now(UTC)
            authorized = await _authorized(session, launch, oid, at)
            if not authorized or authorized[1] != request:
                counts["fallback"] += 1
                if status != "settled":
                    counts["failed"] = 1
                    break
                continue
            row = authorized[0]
            opening = dict(
                row.metadata_json["opening"],
                assessed_at=at.isoformat(),
                version=attempt.policy,
                model=attempt.model,
                request=attempt.digest,
            )
            if status == "settled":
                opening.update(input_tokens=payload["usage"]["input_tokens"], usd=str(actual))
            if status == "settled" and score is not None:
                opening.update(method="decisions", probability=score, selected=score >= 0.50)
                counts["scored"] += 1
            else:
                opening.update(reason=reason if status == "settled" else status)
                counts["fallback"] += 1
            row.metadata_json = {**row.metadata_json, "opening": opening}
        if status != "settled":
            counts["failed"] = 1
            break
    return counts
