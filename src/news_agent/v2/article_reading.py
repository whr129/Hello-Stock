"""Read selected publisher pages privately. Never upgrade a headline to issuer evidence."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Self

from pydantic import AwareDatetime, Field, StrictBool, model_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from news_agent.bot.public_evidence import display_evidence
from news_agent.discovery import reported_events
from news_agent.discovery.budget import Attempt, ProviderBudget, reserve_provider, settle_provider
from news_agent.discovery.coverage import Contract, Policy
from news_agent.discovery.proposal_contracts import decode
from news_agent.discovery.provider import ProviderLaunch, send_request
from news_agent.discovery.ranking_c import RankingLaunch
from news_agent.ingestion.pacing import reserve_host
from news_agent.ingestion.publisher import DownloadError, download
from news_agent.settings import Settings
from news_agent.storage.models import Source
from news_agent.v2.capture import _lock, source_identity
from news_agent.v2.discovery import _latest_public
from news_agent.v2.event_groups import describe, group_events, matches_hint
from news_agent.v2.feed_catalog import (
    ISSUER_FEEDS,
    ISSUER_FRESHNESS,
    issuer_release_url,
    issuer_source_ticker,
)
from news_agent.v2.headline_review import HeadlineLaunch, _current
from news_agent.v2.headlines import IDENTITY
from news_agent.v2.importance import decisions_maximum, usage_cost
from news_agent.v2.models import ArticleReading, MarketObservation
from news_agent.v2.registry import Registry, load_registry
from news_agent.v2.scoring import input_digest

_LEASE = timedelta(minutes=5)
_VERSION = "reported-events-v2"


class ExtractionLaunch(Contract):
    approved: StrictBool
    monthly_usd: Decimal = Field(gt=0, le=5)
    pricing_expires: AwareDatetime


class ArticleLaunch(Contract):
    approved: StrictBool
    database: str
    scope_id: str
    publishers: tuple[Policy, ...] = Field(max_length=500)
    decisions: ExtractionLaunch | None = None

    @model_validator(mode="after")
    def distinct_publishers(self) -> Self:
        for i, policy in enumerate(self.publishers):
            if policy.issuer or policy.host == "data.gdeltproject.org":
                raise ValueError("Publisher policies must be independent of GDELT and issuers")
            if any(
                other.host == policy.host
                and (other.path.startswith(policy.path) or policy.path.startswith(other.path))
                for other in self.publishers[:i]
            ):
                raise ValueError("Overlapping publisher permissions")
        return self


def _policy(
    launch: ArticleLaunch, row: MarketObservation, settings: Settings, now: datetime
) -> Policy | None:
    opening = row.metadata_json.get("opening", {})
    if opening.get("selected") is not True or row.metadata_json.get("story_root_id"):
        return None
    method = opening.get("method")
    if method == "local":
        # Do not outrun the scoring worker when its initial local estimate is provisional.
        if opening.get("reason") == "denied" or (
            settings.headline_review_launch_json and not opening.get("reason")
        ):
            return None
    else:
        score = opening.get("probability")
        if method != "decisions" or type(score) not in (int, float) or not 0.5 <= score <= 1:
            return None
    if opening.get("digest") != input_digest(
        dict(scope=launch.scope_id, title=row.title, tickers=opening.get("tickers"))
    ) or not display_evidence(row.title, row.url or ""):
        return None
    return next((
        p for p in launch.publishers
        if p.valid_from <= row.observed_at and p.admits(row.url, now)
    ), None)


def _binding(row: MarketObservation, policy: Policy) -> str:
    rights = policy.model_dump(mode="json")
    rights["uses"] = sorted(policy.uses)
    return input_digest(dict(
        id=row.id, revision=row.revision, title=row.title, url=row.url,
        opening=row.metadata_json["opening"], policy=rights,
    ))


async def _registry(session: AsyncSession, launch: ArticleLaunch) -> Registry | None:
    if not launch.approved or (
        await session.scalar(select(func.current_database())) != launch.database
    ):
        return None
    registry = await load_registry(session)
    return registry if registry and registry.manifest()["scope_id"] == launch.scope_id else None


async def _queue(session: AsyncSession, launch: ArticleLaunch, now: datetime):
    if not launch.publishers or not await _registry(session, launch):
        return None
    query = await _current(session, now, launch.scope_id)
    if query is None:
        return None
    return query.where(
        func.split_part(MarketObservation.url, "/", 3).in_({p.host for p in launch.publishers}),
        MarketObservation.metadata_json["opening"]["selected"].as_boolean().is_(True)
    )


async def _authorized(session, settings, launch, oid, binding):
    # Serialize the final check with registry changes and new headline revisions.
    await _lock(session, IDENTITY)
    now = datetime.now(UTC)
    if (
        not settings.change_capture_enabled
        or not settings.article_reading_launch_json
        or ArticleLaunch.model_validate_json(settings.article_reading_launch_json) != launch
    ):
        return False
    query = await _queue(session, launch, now)
    if query is None:
        return False
    row = await session.scalar(query.where(MarketObservation.id == oid).with_for_update())
    return (
        row is not None
        and (policy := _policy(launch, row, settings, now)) is not None
        and binding == _binding(row, policy)
    )


async def _assist(factory, settings, launch, row, policy, binding, packet):
    option = launch.decisions
    now = datetime.now(UTC)
    if not option or not option.approved or not settings.openai_api_key.strip():
        return None, "local"
    if now >= option.pricing_expires or not policy.allows(now, "model"):
        return None, "denied"
    for config, contract in (
        (settings.headline_review_launch_json, HeadlineLaunch),
        (settings.discovery_approval_launch_json, ProviderLaunch),
        (settings.discovery_ranking_launch_json, RankingLaunch),
    ):
        if config:
            try:
                other = contract.model_validate_json(config)
            except ValueError:
                return None, "invalid_launch"
            if other.approved and (other.database, other.monthly_usd) != (
                launch.database, option.monthly_usd
            ):
                return None, "budget_mismatch"
    budget = ProviderBudget("production", option.monthly_usd, option.approved, launch.database)
    attempt = Attempt(
        "extraction", input_digest(packet.body), binding, packet.body["model"], _VERSION,
        decisions_maximum(packet),
    )
    async with factory.begin() as session:
        if not await _authorized(session, settings, launch, row.id, binding):
            return None, "stale"
        now = datetime.now(UTC)
        if now >= option.pricing_expires or not policy.allows(now, "model"):
            return None, "denied"
        state = await reserve_provider(session, budget, attempt, worker="production", now=now)
        if state != "reserved":
            return None, state
    payload = actual = None
    try:
        async with asyncio.timeout(15):
            payload = decode(await send_request(settings.openai_api_key, packet))
        actual = usage_cost(payload)
    except Exception:
        # Neither private input nor untrusted provider errors belong in scheduler traces.
        pass
    finally:
        async with factory.begin() as session:
            state = await settle_provider(session, budget, attempt, actual=actual)
    return (payload if state == "settled" else None), state


async def _read(
    factory, settings, launch, row, policy, registry: Registry
) -> tuple[str, int, str | None]:
    now = datetime.now(UTC)
    binding = _binding(row, policy)
    expires = min(policy.expires, now + timedelta(days=settings.article_retention_days))
    async with factory.begin() as session:
        if expires <= now or not await _authorized(session, settings, launch, row.id, binding):
            return "stale", 0, None
        values = dict(started_at=now, expires_at=expires, status="reading", receipt={})
        claim = insert(ArticleReading).values(observation_id=row.id, **values)
        claimed = await session.scalar(
            claim.on_conflict_do_update(
                index_elements=[ArticleReading.observation_id], set_=values,
                where=and_(
                    ArticleReading.status == "reading", ArticleReading.started_at < now - _LEASE
                ),
            ).returning(ArticleReading.observation_id)
        )
        if claimed is None:
            return "duplicate", 0, None

    async def before_get(delay: float) -> bool:
        # Share the publisher's delay across workers. Never hold a transaction over HTTP.
        await reserve_host(factory, Source(
            provider="rss", url=row.url, external_account=row.url,
            config={"provider_min_interval_seconds": delay},
        ))
        async with factory.begin() as session:
            return await _authorized(session, settings, launch, row.id, binding)

    receipt = {}
    outcome = None
    try:
        page = await download(row.url, row.title, row.observed_at, policy, before_get=before_get)
    except DownloadError as error:
        status = error.code
    else:
        retrieved = datetime.now(UTC)
        paragraphs = page.paragraphs[:12]
        # A ticker hint is a reason to read, never evidence that the company acted.
        hints = row.metadata_json["opening"]["tickers"]
        events = [e for e in reported_events.extract(paragraphs, registry.members)
                  if matches_hint(e, registry, hints)]
        method, outcome = "local", "local"
        options = [e for e in events if max(e.paragraphs) <= 5]
        if (not events or len(options) > 1) and launch.decisions and launch.decisions.approved:
            if events:
                packet = reported_events.request(paragraphs, registry.members)
                parse = reported_events.parse
            else:
                packet = reported_events.proposal_request(
                    paragraphs, registry.members,
                    eligible=lambda e: matches_hint(e, registry, hints),
                )
                parse = reported_events.parse_proposal
            if packet:
                payload, outcome = await _assist(
                    factory, settings, launch, row, policy, binding, packet
                )
                if payload is not None:
                    try:
                        proposed = parse(packet, payload, paragraphs)
                    except (KeyError, TypeError, ValueError):
                        outcome = "invalid_response"
                    else:
                        if proposed and matches_hint(proposed, registry, hints) and (
                            not events or proposed in options
                        ):
                            method = "decisions" if events else "decisions_proposal"
                            if events:
                                events.remove(proposed)
                            events.insert(0, proposed)
                        else:
                            outcome = "abstained"
        status = "candidate" if events else "abstained"
        receipt = dict(
            binding=binding, publisher=policy.publisher, source=policy.source,
            rights_ref=policy.rights_ref, version=_VERSION, method=method, model_result=outcome,
            published_at=page.published_at.isoformat(), retrieved_at=retrieved.isoformat(),
            body_sha256=sha256("\n".join(page.paragraphs).encode()).hexdigest(),
            paragraphs=paragraphs,
            events=[describe(e, paragraphs, registry, row.id) for e in events],
        )

    async with factory.begin() as session:
        valid = await _authorized(session, settings, launch, row.id, binding)
        reading = await session.get(ArticleReading, row.id, with_for_update=True)
        if not reading or reading.started_at != now:
            return "stale", 0, outcome
        if not valid or datetime.now(UTC) >= expires:
            status, receipt = "stale", {}
        elif receipt:
            receipt["known_at"] = datetime.now(UTC).isoformat()
        reading.status, reading.receipt = status, receipt
    return status, len(receipt.get("events", [])), outcome


def _releases(now: datetime):
    return _latest_public(now).add_columns(Source).where(
        Source.provider == "issuer_rss",
        MarketObservation.eligible.is_(True),
        MarketObservation.published_at.between(now - ISSUER_FRESHNESS, now),
        MarketObservation.excerpt.is_not(None),
    )


def _issuer(row: MarketObservation, source: Source, registry: Registry) -> str | None:
    ticker = issuer_source_ticker(source)
    company = registry.find(ticker) if ticker else None
    if (
        not company or company.issuer_id != ISSUER_FEEDS[ticker][2]
        or row.source_identity != source_identity(source)
        or row.metadata_json.get("issuer_id") != company.issuer_id
        or row.metadata_json.get("issuer_ticker") != ticker
        or row.metadata_json.get("historical_partial")
        or row.provider_key != row.url or not issuer_release_url(ticker, row.url or "")
        or row.published_at > row.observed_at
    ):
        return None
    return company.ticker


async def _read_issuers(session, registry: Registry, now: datetime, days: int) -> int:
    """Reuse captured text locally. Official source identity never grants model access."""
    scope = registry.manifest()["scope_id"]
    rows = await session.execute(
        _releases(now)
        .where(MarketObservation.metadata_json["issuer_id"].as_string().in_(
            [c.issuer_id for c in registry.members if c.official_feed]
        ))
        .where(~select(ArticleReading.observation_id).where(
            ArticleReading.observation_id == MarketObservation.id
        ).exists())
        .order_by(MarketObservation.id.desc()).limit(100)
    )
    count = 0
    for row, source in rows:
        ticker = _issuer(row, source, registry)
        if not ticker or not (owner := registry.find(ticker)):
            continue
        paragraphs = tuple(row.excerpt.splitlines()[:12])
        events = [
            describe(e, paragraphs, registry, row.id)
            for e in reported_events.issuer_actions(paragraphs, registry.members, owner)
            if matches_hint(e, registry, [ticker])
        ]
        receipt = dict(
            binding=row.fingerprint, publisher=source.name, source=source.url,
            version=_VERSION, method="local", scope=scope, issuer_ticker=ticker,
            known_at=datetime.now(UTC).isoformat(),
            published_at=row.published_at.isoformat(), retrieved_at=row.observed_at.isoformat(),
            body_sha256=sha256(row.excerpt.encode()).hexdigest(), events=events,
        )
        saved = await session.scalar(
            insert(ArticleReading).values(
                observation_id=row.id, started_at=now, expires_at=now + timedelta(days=days),
                status="candidate" if events else "abstained", receipt=receipt,
            ).on_conflict_do_nothing().returning(ArticleReading.observation_id)
        )
        if saved:
            count += len(events)
    return count


async def read_cycle(factory: async_sessionmaker, settings: Settings) -> dict[str, int]:
    if not settings.change_capture_enabled or not settings.article_reading_launch_json:
        return {"disabled": 1}
    try:
        launch = ArticleLaunch.model_validate_json(settings.article_reading_launch_json)
    except ValueError:
        return {"invalid_launch": 1, "failed": 1}
    now = datetime.now(UTC)
    async with factory.begin() as session:
        registry = await _registry(session, launch)
        if registry is None:
            return {"inactive": 1}
        issued = await _read_issuers(session, registry, now, settings.article_retention_days)
        counts = {"attempted": 0, "events": issued, "failed": 0}
        if issued:
            counts["issuer_events"] = issued
        query = await _queue(session, launch, now)
        if query is None:
            return counts
        rows = await session.scalars(
            query.outerjoin(ArticleReading, ArticleReading.observation_id == MarketObservation.id)
            .where(or_(
                ArticleReading.observation_id.is_(None),
                and_(ArticleReading.status == "reading", ArticleReading.started_at < now - _LEASE),
            ))
            .order_by(MarketObservation.observed_at.desc(), MarketObservation.id.desc())
        )
        batch = {}
        for row in rows:
            if policy := _policy(launch, row, settings, now):
                batch.setdefault(policy.host, (row, policy))
                if len(batch) == 5:
                    break
    counts["attempted"] = len(batch)
    for row, policy in batch.values():
        status, count, outcome = await _read(factory, settings, launch, row, policy, registry)
        counts[status] = counts.get(status, 0) + 1
        counts["events"] += count
        if outcome and outcome != "local":
            key = "model_" + outcome
            counts[key] = counts.get(key, 0) + 1
        if status in {"network", "http_error", "timeout", "robots_unconfirmed"} or outcome not in {
            None, "local", "settled", "abstained", "denied", "stale", "limit", "required_only",
        }:
            counts["failed"] += 1
    return counts


async def recent_events(
    session: AsyncSession, settings: Settings, *, grouped: bool = False
) -> list[dict]:
    """Private inspection only. Never return stored body text beyond the current quote grant."""
    if not settings.change_capture_enabled or not settings.article_reading_launch_json:
        return []
    launch = ArticleLaunch.model_validate_json(settings.article_reading_launch_json)
    now = datetime.now(UTC)
    registry = await _registry(session, launch)
    if registry is None:
        return []

    async def candidates(query):
        return await session.execute(
            query.join(ArticleReading, ArticleReading.observation_id == MarketObservation.id)
            .add_columns(ArticleReading.receipt)
            .where(ArticleReading.status == "candidate", ArticleReading.expires_at > now,
                   ArticleReading.receipt["version"].as_string() == _VERSION)
            .order_by(ArticleReading.started_at.desc(), MarketObservation.id.desc())
        )

    results = []

    def include(row, receipt, status, paragraphs, remaining):
        quotes = {}
        for event in receipt["events"]:
            for index in event["paragraphs"]:
                line = paragraphs[index - 1]
                if index not in quotes and len(line) <= remaining:
                    quotes[index] = line
                    remaining -= len(line)
        results.append(dict(
            status=status, observation_id=row.id, revision=row.revision,
            issuer_ticker=receipt.get("issuer_ticker"),
            known_at=receipt["known_at"],
            observed_at=row.observed_at.isoformat(), body_sha256=receipt["body_sha256"],
            url=row.url, publisher=receipt["publisher"], published_at=receipt["published_at"],
            retrieved_at=receipt["retrieved_at"], method=receipt["method"],
            events=receipt["events"], quotes=quotes,
        ))
    for row, source, receipt in await candidates(_releases(now)):
        if (
            receipt.get("issuer_ticker")
            and _issuer(row, source, registry) == receipt["issuer_ticker"]
            and receipt["binding"] == row.fingerprint
            and receipt.get("scope") == launch.scope_id
        ):
            include(row, receipt, "issuer_release", row.excerpt.splitlines(), 0)
    query = await _queue(session, launch, now)
    if query is not None:
        for row, receipt in await candidates(query):
            policy = _policy(launch, row, settings, now)
            if (
                policy and policy.allows(now, "quote")
                and _binding(row, policy) == receipt["binding"]
                and (not grouped or policy.allows(now, "index"))
            ):
                include(row, receipt, "reported_unverified",
                        receipt["paragraphs"], policy.quote_limit)
    results.sort(key=lambda r: (r["known_at"], r["observation_id"]), reverse=True)
    return group_events(results) if grouped else results[:50]
