"""Freeze public research once so readers never trigger scoring or retrieval writes."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from news_agent.storage.models import Source
from news_agent.storage.queries import distinct_on
from news_agent.v2.eligibility import PILOT_FEEDS, approved_source, issuer_pages_current
from news_agent.v2.models import (
    EventAssessment,
    EventEvidence,
    EventIssuer,
    EventRevision,
    MarketObservation,
    ProjectionRun,
    RunItem,
    Theme,
    ThemeCompany,
    ThemeEvent,
    ThemeSnapshot,
    UniverseMember,
    UniverseVersion,
)
from news_agent.v2.pilot_sources import issuer_source_ticker, roster_feeds
from news_agent.v2.ranking import priority, ranked_companies
from news_agent.v2.scoring import (
    OPENAI_DECISION_MODEL,
    PROMPT_VERSION,
    input_digest,
    observation_key,
    research_inputs,
)

SCORE_VERSION = "materiality-v3.1"


class ProjectionPayload(TypedDict):
    run_id: int
    as_of: str
    window_start: str
    list_version: str
    score_version: str
    coverage: dict[str, Any]
    companies: list[dict[str, Any]]
    industries: list[dict[str, Any]]
    events: list[dict[str, Any]]
    themes: list[dict[str, Any]]


def aggregate_companies(
    members: list[dict],
    events: list[dict],
    *,
    checked_ids: set[str],
) -> tuple[list[dict], list[dict]]:
    """One maximum per directly affected issuer; incomplete industries remain unranked."""
    companies = ranked_companies(members, events, checked_ids=checked_ids)
    groups = defaultdict(list)
    for company in companies:
        groups[company["industry"]].append(company)
    industries = []
    for industry, group in groups.items():
        checked = [c for c in group if c["checked"]]
        affected = [c for c in checked if c["materiality"] is not None and c["materiality"] >= 2]
        ranked = sorted((c for c in group if c["event_ids"]), key=priority)
        comparable = len(checked) == len(group) and len(checked) >= 5
        industries.append(
            {
                "industry": industry,
                "eligible": len(group),
                "checked": len(checked),
                "affected": len(affected),
                "breadth": len(affected) / len(checked) if comparable else None,
                "highest_materiality": ranked[0]["materiality"] if ranked else None,
                "companies": ranked[:3],
            }
        )
    industries.sort(
        key=lambda g: (
            g["breadth"] is None,
            -(g["breadth"] or 0),
            -(g["highest_materiality"] or 0),
            g["industry"],
        )
    )
    return companies, industries


def covered_issuers(
    sources: list[Source], members: list[UniverseMember], cutoff: datetime, activated_at: datetime
) -> set[str]:
    """A successful issuer poll covers only its dated owner, never the entire roster."""
    owners = roster_feeds(members)
    earliest = max(activated_at, cutoff - timedelta(hours=2))
    covered = set()
    for source in sources:
        ticker = issuer_source_ticker(source)
        if not ticker or source.last_error or not source.last_success_at:
            continue
        if not issuer_pages_current(source.config or {}, earliest, cutoff):
            continue
        if ticker in owners and earliest <= source.last_success_at <= cutoff:
            covered.add(owners[ticker])
    return covered


async def publish_projection(
    session_factory: async_sessionmaker,
    *,
    cutoff: datetime,
    previous_run_id: int | None = None,
) -> int | None:
    try:
        return await _publish_projection(
            session_factory,
            cutoff=cutoff,
            previous_run_id=previous_run_id,
        )
    except IntegrityError:
        # A competing repeatable-read publisher may have won the unique run key.
        async with session_factory() as session:
            winner = await session.scalar(
                select(ProjectionRun.id).where(
                    ProjectionRun.cutoff == cutoff,
                    ProjectionRun.score_version == SCORE_VERSION,
                    ProjectionRun.previous_run_id == previous_run_id,
                    ProjectionRun.status == "completed",
                )
            )
            if winner is None:
                raise
            return winner


async def _publish_projection(
    session_factory: async_sessionmaker,
    *,
    cutoff: datetime,
    previous_run_id: int | None = None,
) -> int | None:
    if cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("Projection cutoff requires a timezone")
    cutoff = cutoff.astimezone(UTC)
    async with session_factory.begin() as session:
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        # Serializes publication at a cutoff without replacing an existing completed run.
        await session.execute(text("SELECT pg_advisory_xact_lock(72819431)"))
        previous = await session.get(ProjectionRun, previous_run_id) if previous_run_id else None
        if previous_run_id and (
            previous is None or previous.status != "completed" or previous.cutoff >= cutoff
        ):
            raise ValueError("Previous run must be completed before the cutoff")
        existing = await session.scalar(
            select(ProjectionRun.id).where(
                ProjectionRun.cutoff == cutoff,
                ProjectionRun.score_version == SCORE_VERSION,
                ProjectionRun.previous_run_id == previous_run_id,
                ProjectionRun.status == "completed",
            )
        )
        if existing:
            return existing
        universe = await session.scalar(
            select(UniverseVersion)
            .where(
                UniverseVersion.effective_at <= cutoff,
                UniverseVersion.imported_at <= cutoff,
                UniverseVersion.activated_at.is_not(None),
                UniverseVersion.activated_at <= cutoff,
            )
            .order_by(
                UniverseVersion.activated_at.desc(),
                UniverseVersion.effective_at.desc(),
                UniverseVersion.list_version.desc(),
            )
            .limit(1)
        )
        if universe is None:
            return None
        members = list(
            await session.scalars(
                select(UniverseMember)
                .where(
                    UniverseMember.list_version == universe.list_version,
                )
                .order_by(UniverseMember.rank)
            )
        )
        member_ids = {m.issuer_id for m in members}
        sources = list(
            await session.scalars(
                select(Source).where(
                    Source.owner_user_id.is_(None),
                    Source.enabled.is_(True),
                )
            )
        )
        owners = roster_feeds(members)
        sources = [
            s for s in sources
            if s.provider != "issuer_rss" or issuer_source_ticker(s) in owners
        ]
        kinds = {approved_source(s) for s in sources}
        gaps = ["missing_approved_feed:" + k for k in PILOT_FEEDS if k not in kinds]
        for source in sources:
            if approved_source(source) in PILOT_FEEDS:
                interval = 3600  # Required feeds must have succeeded within two scheduler hours.
                if source.last_success_at is None or not (
                    cutoff - timedelta(seconds=interval * 2) <= source.last_success_at <= cutoff
                ):
                    gaps.append("stale_source:" + str(source.id))
        boundary = previous.cutoff if previous else cutoff - timedelta(days=1)
        rows = list(
            await session.scalars(
                distinct_on(select(EventRevision), EventRevision.event_key)
                .where(
                    EventRevision.known_at <= cutoff,
                    EventRevision.known_at >= universe.activated_at,
                    EventRevision.known_at > boundary,
                    EventRevision.payload["historical_partial"].as_boolean().is_not(True),
                )
                .order_by(
                    EventRevision.event_key,
                    EventRevision.revision.desc(),
                )
            )
        )
        events, item_records, unchecked = [], [], set()
        for event in rows:
            linked = (
                await session.execute(
                    select(MarketObservation, Source)
                    .join(
                        EventEvidence,
                        EventEvidence.observation_id == MarketObservation.id,
                    )
                    .join(Source, Source.id == MarketObservation.source_id)
                    .where(
                        EventEvidence.event_revision_id == event.id,
                        EventEvidence.relationship == "supports",
                        MarketObservation.metadata_json["historical_partial"]
                        .as_boolean()
                        .is_not(True),
                        MarketObservation.public.is_(True),
                        MarketObservation.observed_at <= cutoff,
                        MarketObservation.published_at <= cutoff,
                        Source.owner_user_id.is_(None),
                        Source.enabled.is_(True),
                    )
                    .order_by(MarketObservation.id)
                )
            ).all()
            if not linked:
                continue
            evidence_ids = {o.id for o, _ in linked}
            relations = (
                await session.execute(
                    select(EventIssuer.observation_id, EventIssuer.issuer_id).where(
                        EventIssuer.event_revision_id == event.id,
                        EventIssuer.relationship == "direct",
                        EventIssuer.observation_id.in_(evidence_ids),
                    )
                )
            ).all()
            direct = defaultdict(set)
            for observation_id, issuer_id in relations:
                if issuer_id in member_ids:
                    direct[observation_id].add(issuer_id)
            issuers = {issuer for ids in direct.values() for issuer in ids}
            if not issuers and not any(approved_source(s) in PILOT_FEEDS for _, s in linked):
                continue
            inputs = research_inputs(event.event_type, linked, direct, member_ids, cutoff)
            qualifies = inputs is not None and event.status == "active"
            assessment = None
            if qualifies:
                # A public observation can still lose research eligibility. Match the
                # exact inputs used by the scorer, including issuer attribution.
                assessment = await session.scalar(
                    select(EventAssessment)
                    .where(
                        EventAssessment.event_revision_id == event.id,
                        EventAssessment.status == "completed",
                        EventAssessment.assessed_at <= cutoff,
                        EventAssessment.provider == "openai",
                        EventAssessment.model == OPENAI_DECISION_MODEL,
                        EventAssessment.prompt_version == PROMPT_VERSION,
                        EventAssessment.input_digest == input_digest(inputs.payload),
                    )
                    .order_by(EventAssessment.assessed_at.desc(), EventAssessment.id.desc())
                    .limit(1)
                )
                # The first citations should support the recorded assessment.
                linked = sorted(linked, key=lambda pair: pair[0].id not in inputs.qualified_ids)
            if assessment is not None:
                issuers &= set(inputs.payload["issuer_ids"])
            if assessment is None and event.status == "active":
                unchecked.update(issuers)
                if qualifies and not issuers:
                    gaps.append("unscored_macro:" + str(event.id))
            # Prefer qualified evidence, then distinct reports, then their mirrors.
            # Retain every visible citation and the full audit of observation IDs.
            reports, copies = {}, []
            change = event.payload.get("change")
            for observation, source in linked:
                key = observation_key(observation)
                if key in reports:
                    copies.append((observation, source))
                else:
                    reports[key] = (observation, source)
            if change == "corroborated" and copies and len(reports) == 1:
                change = "reprint"
            evidence = [
                {
                    "id": o.id,
                    "title": o.title,
                    "url": o.url,
                    "published_at": o.published_at.isoformat() if o.published_at else None,
                    "observed_at": o.observed_at.isoformat(),
                    "excerpt": o.excerpt,
                    "origin": o.origin,
                    "link_status": "unverified" if o.url else "missing",
                }
                for o, _ in [*reports.values(), *copies]
            ]
            item = {
                "event_id": event.id,
                "event_key": event.event_key,
                "revision": event.revision,
                "event_type": event.event_type,
                "change": change,
                "status": event.status,
                "known_at": event.known_at.isoformat(),
                "known_timestamp": event.known_at.timestamp(),
                "issuer_ids": sorted(issuers),
                "materiality": float(assessment.materiality)
                if assessment and assessment.materiality is not None
                else None,
                "review_eligible": qualifies,
                "issuer_support": inputs.issuer_support if qualifies else {},
                "eligible_issuer_ids": sorted(issuers & inputs.issuer_support.keys())
                if qualifies else [],
                "assessment_known_at": assessment.assessed_at.isoformat() if assessment else None,
                "assessment_cost_usd": float(assessment.cost_usd) if assessment else None,
                "assessment_id": assessment.id if assessment else None,
                "score_drivers": {
                    "formula": "sum(level * probability), levels 0 through 3",
                    "probabilities": assessment.probabilities,
                    "model": assessment.model,
                    "prompt_version": assessment.prompt_version,
                }
                if assessment
                else None,
                "independent_sources": len({o.origin for o, _ in reports.values()}),
                "evidence": evidence,
                "assessment_status": "completed" if assessment else "unscored",
            }
            events.append(item)
            item_records.append(
                (event.id, assessment.id if assessment else None, evidence_ids, issuers, item)
            )
        covered = covered_issuers(sources, members, cutoff, universe.activated_at)
        checked = covered - unchecked if not gaps else set()
        if not covered:
            gaps.append("company_feed_unavailable")
        elif covered != member_ids:
            gaps.append("company_feed_partial")
        member_data = [
            {"issuer_id": m.issuer_id, "ticker": m.ticker, "name": m.name, "industry": m.industry}
            for m in members
        ]
        companies, industries = aggregate_companies(member_data, events, checked_ids=checked)
        coverage = {
            "eligible": len(members),
            "issuer_feeds_matched": len(covered),
            "checked": len(checked),
            "gaps": gaps,
            "unscored_issuers": sorted(unchecked),
            "baseline_available": previous is not None,
            "last_source_success": min(
                (s.last_success_at for s in sources if approved_source(s) and s.last_success_at),
                default=None,
            ),
        }
        if coverage["last_source_success"] is not None:
            coverage["last_source_success"] = coverage["last_source_success"].isoformat()
        run = ProjectionRun(
            cutoff=cutoff,
            list_version=universe.list_version,
            previous_run_id=previous_run_id,
            score_version=SCORE_VERSION,
            status="building",
            coverage=coverage,
        )
        session.add(run)
        await session.flush()
        for event_id, assessment_id, evidence_ids, issuers, item in item_records:
            session.add(
                RunItem(
                    run_id=run.id,
                    event_revision_id=event_id,
                    assessment_id=assessment_id,
                    evidence_ids=sorted(evidence_ids),
                    issuer_ids=sorted(issuers),
                    payload=item,
                )
            )
        themes = await _theme_snapshots(session, run, cutoff)
        run.payload = {
            "run_id": run.id,
            "as_of": cutoff.isoformat(),
            "window_start": boundary.isoformat(),
            "list_version": universe.list_version,
            "score_version": SCORE_VERSION,
            "coverage": coverage,
            "companies": companies,
            "industries": industries,
            "events": events,
            "themes": themes,
        }
        run.status, run.completed_at = "completed", datetime.now(UTC)
        return run.id


def theme_growth(current: int, prior: int, cutoffs: list[datetime], cutoff: datetime):
    start = cutoff - timedelta(days=14)
    checkpoints = [start, *cutoffs, cutoff]
    if any(b - a > timedelta(hours=2) for a, b in zip(checkpoints, checkpoints[1:], strict=False)):
        return None, "historical_source_coverage_unavailable"
    if not prior:
        return None, "no_prior_events"
    return (current - prior) / prior, None


async def _theme_snapshots(session: Any, run: ProjectionRun, cutoff: datetime) -> list[dict]:
    themes = list(
        await session.scalars(
            distinct_on(select(Theme), Theme.id)
            .where(
                Theme.known_at <= cutoff,
            )
            .order_by(Theme.id, Theme.version.desc())
        )
    )
    result = []
    for theme in themes:
        if theme.status not in {"emerging", "active", "cooling"}:
            continue
        latest = (
            distinct_on(select(EventRevision.id), EventRevision.event_key)
            .where(
                EventRevision.known_at <= cutoff,
                EventRevision.payload["historical_partial"].as_boolean().is_not(True),
            )
            .order_by(EventRevision.event_key, EventRevision.revision.desc())
        )
        rows = (
            await session.execute(
                select(
                    EventRevision.event_key,
                    EventRevision.known_at,
                    MarketObservation.origin,
                    MarketObservation.id,
                )
                .join(
                    ThemeEvent,
                    ThemeEvent.event_revision_id == EventRevision.id,
                )
                .join(MarketObservation, MarketObservation.id == ThemeEvent.observation_id)
                .join(
                    Source,
                    Source.id == MarketObservation.source_id,
                )
                .where(
                    ThemeEvent.theme_id == theme.id,
                    ThemeEvent.theme_version == theme.version,
                    EventRevision.id.in_(latest),
                    EventRevision.known_at <= cutoff,
                    MarketObservation.observed_at <= cutoff,
                    MarketObservation.public.is_(True),
                    MarketObservation.published_at <= cutoff,
                    Source.owner_user_id.is_(None),
                    Source.enabled.is_(True),
                    EventRevision.status == "active",
                )
            )
        ).all()
        first: dict[str, datetime] = {}
        for key, at, _, _ in rows:
            first[key] = min(at, first.get(key, at))
        current = {k for k, t in first.items() if cutoff - timedelta(days=7) <= t < cutoff}
        prior = {
            k
            for k, t in first.items()
            if cutoff - timedelta(days=14) <= t < cutoff - timedelta(days=7)
        }
        checkpoints = []
        if not run.coverage["gaps"] and theme.known_at <= cutoff - timedelta(days=14):
            checkpoints = list(
                await session.scalars(
                    select(ProjectionRun.cutoff)
                    .join(ThemeSnapshot)
                    .where(
                        ThemeSnapshot.theme_id == theme.id,
                        ThemeSnapshot.theme_version == theme.version,
                        ProjectionRun.list_version == run.list_version,
                        ProjectionRun.score_version == run.score_version,
                        ProjectionRun.status == "completed",
                        ProjectionRun.coverage["gaps"] == [],
                        ProjectionRun.completed_at <= cutoff,
                        ProjectionRun.cutoff >= cutoff - timedelta(days=14),
                        ProjectionRun.cutoff < cutoff,
                    )
                    .order_by(ProjectionRun.cutoff)
                )
            )
        growth, gap = theme_growth(len(current), len(prior), checkpoints, cutoff)
        payload = {
            "theme_id": theme.id,
            "version": theme.version,
            "name": theme.name,
            "status": theme.status,
            "current_events": len(current),
            "prior_events": len(prior),
            "growth": growth,
            "coverage_gap": gap,
        }
        exposures = (
            await session.execute(
                select(ThemeCompany, MarketObservation)
                .join(
                    MarketObservation,
                    MarketObservation.id == ThemeCompany.observation_id,
                )
                .join(Source, Source.id == MarketObservation.source_id)
                .where(
                    ThemeCompany.theme_id == theme.id,
                    ThemeCompany.theme_version == theme.version,
                    ThemeCompany.valid_from <= cutoff,
                    (ThemeCompany.valid_until.is_(None) | (ThemeCompany.valid_until > cutoff)),
                    MarketObservation.public.is_(True),
                    MarketObservation.observed_at <= cutoff,
                    MarketObservation.published_at <= cutoff,
                    Source.owner_user_id.is_(None),
                    Source.enabled.is_(True),
                )
            )
        ).all()
        payload["evidence_ids"] = sorted({r[3] for r in rows} | {o.id for _, o in exposures})
        payload["inferred_exposure"] = [
            {
                "issuer_id": relation.issuer_id,
                "role": relation.role,
                "evidence_id": observation.id,
                "url": observation.url,
                "valid_from": relation.valid_from.isoformat(),
                "relationship": "inferred_theme_exposure",
            }
            for relation, observation in exposures
        ]
        session.add(
            ThemeSnapshot(
                run_id=run.id,
                theme_id=theme.id,
                theme_version=theme.version,
                window="7d",
                payload=payload,
            )
        )
        result.append(payload)
    return result
