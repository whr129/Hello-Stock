"""Scheduler-owned research assessments with separate durable spending limits."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from news_agent.alerts.decision import JevDecision, JevError, build_questions
from news_agent.alerts.openai_decision import (
    OPENAI_DECISION_INPUT_PRICE_PER_MILLION,
    OPENAI_DECISION_MODEL,
    OpenAIDecisionClient,
)
from news_agent.ingestion.dedupe import exact_content_key
from news_agent.settings import Settings
from news_agent.storage.models import Source
from news_agent.v2.eligibility import review_eligibility
from news_agent.v2.models import (
    EventAssessment,
    EventEvidence,
    EventIssuer,
    EventRevision,
    MarketObservation,
    ResearchBudget,
    UniverseMember,
    UniverseVersion,
)

PROMPT_VERSION = "research-materiality-v1"
MONEY_QUANTUM = Decimal("0.00000001")
ZERO = Decimal("0")


def research_payload(
    event_type: str, issuer_ids: set[str], observations: list[MarketObservation]
) -> dict[str, Any]:
    return {
        "purpose": "Assess verified materiality for research. Ignore delivery actions.",
        "event_type": event_type,
        "issuer_ids": sorted(issuer_ids),
        "evidence": [
            {
                "id": o.id,
                "revision": o.revision,
                "title": o.title,
                "url": o.url,
                "published_at": o.published_at.isoformat(),
                "observed_at": o.observed_at.isoformat(),
                "text": o.excerpt[:2000],
            }
            for o in observations[:3]
        ],
    }


@dataclass(frozen=True)
class ResearchInputs:
    payload: dict[str, Any]
    issuer_support: dict[str, int]
    qualified_ids: frozenset[int]


def observation_key(row: MarketObservation) -> str | int:
    """Use the full captured content or keep the observation distinct."""
    if len(row.excerpt or "") >= 8000:
        # A legacy excerpt at the storage limit could hide different endings.
        return (row.metadata_json or {}).get("copy_key") or row.id
    return exact_content_key(row.title, row.excerpt) or row.id


def research_inputs(
    event_type: str,
    linked: Iterable[tuple[MarketObservation, Source]],
    direct: dict[int, set[str]],
    members: set[str],
    cutoff: datetime,
) -> ResearchInputs | None:
    """Bind paid and published evidence to the same eligible observations and issuers."""
    observations = {}
    origins = defaultdict(set)
    seen_by_issuer = defaultdict(set)
    for observation, source in sorted(linked, key=lambda pair: pair[0].id):
        issuers = direct.get(observation.id, set()) & members
        if not review_eligibility(
            source,
            observation,
            member_issuer_ids=members,
            direct_issuer_ids=issuers,
            now=cutoff,
        ).eligible:
            continue
        key = observation_key(observation)
        # Never transfer issuer attribution from a copy to unrelated evidence.
        observations.setdefault((key, frozenset(issuers)), observation)
        for issuer in issuers:
            if key not in seen_by_issuer[issuer]:
                origins[issuer].add(observation.origin)
                seen_by_issuer[issuer].add(key)
    if not observations:
        return None
    inputs = list(observations.values())[:3]
    assessed = set().union(*(direct.get(row.id, set()) for row in inputs)) & members
    return ResearchInputs(
        research_payload(event_type, assessed, inputs),
        {issuer: len(hosts) for issuer, hosts in origins.items()},
        frozenset(row.id for row in observations.values()),
    )


def input_digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def request_reservation(payload: dict[str, Any], floor: float) -> Decimal:
    questions = build_questions(())
    tokens = len(json.dumps(payload, ensure_ascii=False).encode()) * len(questions)
    tokens += len(json.dumps(questions).encode()) + 2048 * len(questions)
    upper = tokens * OPENAI_DECISION_INPUT_PRICE_PER_MILLION / 1_000_000
    if not math.isfinite(floor) or floor < 0:
        raise ValueError("Invalid research reservation")
    return Decimal(str(max(floor, upper))).quantize(MONEY_QUANTUM, rounding=ROUND_UP)


def validated_materiality(decision: JevDecision) -> tuple[float, dict[str, float]]:
    probabilities = decision.probabilities.get("materiality", {})
    if set(probabilities) != {"0", "1", "2", "3"}:
        raise ValueError("Missing materiality distribution")
    values = list(probabilities.values())
    if any(not math.isfinite(p) or not 0 <= p <= 1 for p in values):
        raise ValueError("Invalid materiality probabilities")
    if not math.isclose(sum(values), 1, abs_tol=1e-6):
        raise ValueError("Invalid probability total")
    expected = sum(int(level) * p for level, p in probabilities.items())
    if not math.isclose(expected, decision.materiality, abs_tol=1e-6):
        raise ValueError("Inconsistent materiality")
    if decision.provider != "openai" or not (
        decision.model == OPENAI_DECISION_MODEL
        or decision.model.startswith(OPENAI_DECISION_MODEL + "-")
    ):
        raise ValueError("Unexpected research provider")
    return expected, probabilities


async def _cached_assessment(
    session: AsyncSession, event: EventRevision, payload: dict[str, Any], digest: str, now: datetime
) -> str | None:
    """Recheck eligibility first. Only identical requests on this event can be reused."""
    matching = select(EventAssessment).where(
        EventAssessment.input_digest == digest,
        EventAssessment.provider == "openai",
        EventAssessment.model == OPENAI_DECISION_MODEL,
        EventAssessment.prompt_version == PROMPT_VERSION,
    )
    existing = await session.scalar(matching.where(EventAssessment.event_revision_id == event.id))
    if existing is not None:
        return "cached" if existing.status == "completed" else existing.status
    if (event.payload or {}).get("change") != "corroborated":
        return None

    # A reprint can add a revision without changing a single input. Preserve the
    # original request's reservation and record any reuse on the new revision.
    prior = await session.scalar(
        matching.join(EventRevision)
        .where(
            EventRevision.event_key == event.event_key,
            EventRevision.revision < event.revision,
            EventRevision.known_at <= now,
            EventAssessment.status.in_(("completed", "assessing", "unknown")),
        )
        .order_by(EventRevision.revision.desc())
        .limit(1)
    )
    if prior is None:
        return None
    if prior.status != "completed":
        return prior.status
    if prior.assessed_at is None or prior.assessed_at > now:
        return "assessing"
    session.add(
        EventAssessment(
            event_revision_id=event.id,
            input_digest=digest,
            input_payload=payload,
            provider=prior.provider,
            model=prior.model,
            prompt_version=PROMPT_VERSION,
            status="completed",
            created_at=now,
            assessed_at=now,
            materiality=prior.materiality,
            probabilities=prior.probabilities,
            result={**prior.result, "reused_assessment_id": prior.id},
            cost_usd=ZERO,
            reserved_usd=ZERO,
        )
    )
    return "cached"


class ResearchScoringService:
    def __init__(
        self,
        session_factory: async_sessionmaker,
        settings: Settings,
        *,
        client: OpenAIDecisionClient | None = None,
    ) -> None:
        self.factory = session_factory
        self.settings = settings
        self.client = client
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self.client and self._owns_client:
            await self.client.aclose()

    async def process_once(self, *, limit: int = 20) -> dict[str, int]:
        if not getattr(self.settings, "research_decisions_enabled", False):
            return {"disabled": 1}
        if self.client is None and not self.settings.openai_api_key:
            return {"missing_key": 1}
        if not 1 <= limit <= 100:
            raise ValueError("Research batch limit must be between 1 and 100")
        now = datetime.now(UTC)
        async with self.factory() as session:
            ids = list(
                await session.scalars(
                    select(EventRevision.id)
                    .where(
                        EventRevision.status == "active",
                        EventRevision.known_at <= now,
                        EventRevision.payload["historical_partial"].as_boolean().is_not(True),
                        ~select(EventAssessment.id)
                        .where(
                            EventAssessment.event_revision_id == EventRevision.id,
                            EventAssessment.prompt_version == PROMPT_VERSION,
                        )
                        .exists(),
                    )
                    .order_by(EventRevision.known_at.desc(), EventRevision.id.desc())
                    .limit(limit)
                )
            )
        counts: Counter[str] = Counter()
        for event_id in ids:
            status = await self.assess(event_id, now=now)
            counts[status] += 1
            if status in {"budget_exhausted", "universe_unavailable"}:
                break
        return dict(counts)

    async def assess(self, event_revision_id: int, *, now: datetime | None = None) -> str:
        if not getattr(self.settings, "research_decisions_enabled", False):
            return "disabled"
        if self.client is None and not self.settings.openai_api_key:
            return "missing_key"
        now = now or datetime.now(UTC)
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Assessment requires an aware timestamp")
        now = now.astimezone(UTC)
        limit = Decimal(str(getattr(self.settings, "research_monthly_budget_usd", 0)))
        if not limit.is_finite() or limit <= 0:
            return "budget_exhausted"
        async with self.factory.begin() as session:
            event = await session.get(EventRevision, event_revision_id, with_for_update=True)
            if event is None or event.status != "active" or event.known_at > now:
                return "inactive"
            if (event.payload or {}).get("historical_partial"):
                return "historical_backfill"
            newer = await session.scalar(
                select(EventRevision.id)
                .where(
                    EventRevision.event_key == event.event_key,
                    EventRevision.revision > event.revision,
                    EventRevision.known_at <= now,
                )
                .limit(1)
            )
            if newer is not None:
                await self._exclude(session, event.id, "superseded", now)
                return "superseded"
            universe = await session.scalar(
                select(UniverseVersion)
                .where(
                    UniverseVersion.active.is_(True),
                    UniverseVersion.effective_at <= now,
                    UniverseVersion.imported_at <= now,
                )
                .order_by(
                    UniverseVersion.activated_at.desc(),
                    UniverseVersion.effective_at.desc(),
                    UniverseVersion.list_version.desc(),
                )
                .limit(1)
            )
            if universe is None:
                return "universe_unavailable"
            member_ids = set(
                await session.scalars(
                    select(UniverseMember.issuer_id).where(
                        UniverseMember.list_version == universe.list_version,
                    )
                )
            )
            relations = (
                await session.execute(
                    select(
                        EventIssuer.observation_id,
                        EventIssuer.issuer_id,
                    ).where(
                        EventIssuer.event_revision_id == event.id,
                        EventIssuer.relationship == "direct",
                    )
                )
            ).all()
            direct_by_observation: dict[int, set[str]] = {}
            for observation_id, issuer_id in relations:
                direct_by_observation.setdefault(observation_id, set()).add(issuer_id)
            observations = (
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
                    )
                    .order_by(MarketObservation.id)
                )
            ).all()
            inputs = research_inputs(
                event.event_type, observations, direct_by_observation, member_ids, now
            )
            if inputs is None:
                await self._exclude(session, event.id, "ineligible", now)
                return "ineligible"
            payload = inputs.payload
            digest = input_digest(payload)
            cached = await _cached_assessment(session, event, payload, digest, now)
            if cached is not None:
                return cached
            period = now.strftime("%Y-%m")
            await session.execute(
                insert(ResearchBudget)
                .values(
                    period=period,
                    purpose="research",
                    spent_usd=ZERO,
                    reserved_usd=ZERO,
                )
                .on_conflict_do_nothing()
            )
            budget = await session.get(ResearchBudget, (period, "research"), with_for_update=True)
            reserved = request_reservation(
                payload, getattr(self.settings, "research_request_reserve_usd", 0.05)
            )
            if budget.spent_usd + budget.reserved_usd + reserved > limit:
                return "budget_exhausted"
            budget.reserved_usd += reserved
            assessment = EventAssessment(
                event_revision_id=event.id,
                input_digest=digest,
                provider="openai",
                model=OPENAI_DECISION_MODEL,
                prompt_version=PROMPT_VERSION,
                status="assessing",
                input_payload=payload,
                reserved_usd=reserved,
                budget_period=period,
                created_at=now,
            )
            session.add(assessment)
            await session.flush()
            assessment_id = assessment.id
        # The claim and reservation survive process loss. Unknown requests never auto-retry.
        if self.client is None:
            key = self.settings.openai_api_key
            self.client = OpenAIDecisionClient(
                key.get_secret_value() if hasattr(key, "get_secret_value") else str(key or "")
            )
        try:
            decision = await self.client.assess(payload, tickers=())
            score, probabilities = validated_materiality(decision)
            actual = Decimal(str(decision.usage.cost_usd)).quantize(
                MONEY_QUANTUM, rounding=ROUND_UP
            )
            if not actual.is_finite() or actual < 0:
                raise ValueError("Invalid research cost")
        except JevError as error:
            known_cost = error.usage.cost_usd if error.usage is not None else None
            if error.attempts == 0:
                known_cost = 0
            await self._settle(assessment_id, cost=known_cost, error=error.code)
            return "failed" if known_cost is not None else "unknown"
        except Exception as error:
            await self._settle(assessment_id, cost=None, error=type(error).__name__)
            return "unknown"
        await self._settle(
            assessment_id,
            cost=actual,
            decision=decision,
            score=score,
            probabilities=probabilities,
        )
        return "completed"

    @staticmethod
    async def _exclude(session: Any, event_id: int, reason: str, now: datetime) -> None:
        # A durable local outcome lets bounded scans progress past unsupported events.
        if (
            await session.scalar(
                select(EventAssessment.id).where(
                    EventAssessment.event_revision_id == event_id,
                    EventAssessment.input_digest == input_digest({"excluded": reason}),
                    EventAssessment.provider == "local",
                    EventAssessment.prompt_version == PROMPT_VERSION,
                )
            )
            is not None
        ):
            return
        session.add(
            EventAssessment(
                event_revision_id=event_id,
                input_digest=input_digest({"excluded": reason}),
                provider="local",
                model="eligibility",
                prompt_version=PROMPT_VERSION,
                status="excluded",
                last_error=reason,
                created_at=now,
                assessed_at=now,
            )
        )

    async def _settle(
        self,
        assessment_id: int,
        *,
        cost: float | Decimal | None,
        error: str | None = None,
        decision: JevDecision | None = None,
        score: float | None = None,
        probabilities: dict[str, float] | None = None,
    ) -> None:
        async with self.factory.begin() as session:
            item = await session.get(EventAssessment, assessment_id, with_for_update=True)
            if item.status != "assessing":
                raise ValueError("Assessment already settled")
            item.last_error = error
            if cost is None:
                item.status = "unknown"
                return
            amount = Decimal(str(cost)).quantize(MONEY_QUANTUM, rounding=ROUND_UP)
            if not amount.is_finite() or amount < 0:
                raise ValueError("Invalid settlement")
            budget = await session.get(
                ResearchBudget, (item.budget_period, "research"), with_for_update=True
            )
            budget.reserved_usd -= item.reserved_usd
            budget.spent_usd += amount
            item.reserved_usd = ZERO
            item.cost_usd = amount
            item.assessed_at = datetime.now(UTC)
            item.status = "completed" if decision else "failed"
            if decision is not None:
                item.materiality = score
                item.probabilities = [probabilities[str(i)] for i in range(4)]
                item.request_id = decision.request_id
                item.result = {
                    "materiality": score,
                    "probabilities": probabilities,
                    "model": decision.model,
                }


async def reconcile_assessment(
    session_factory: async_sessionmaker,
    assessment_id: int,
    *,
    settled_cost: Decimal,
    request_id: str,
    note: str,
) -> None:
    """Operator-only accounting reconciliation. Never infer a score or retry a request."""
    if (
        not settled_cost.is_finite()
        or settled_cost < 0
        or not request_id.strip()
        or not note.strip()
    ):
        raise ValueError("A verified provider request, nonnegative cost and note are required")
    settled_cost = settled_cost.quantize(MONEY_QUANTUM, rounding=ROUND_UP)
    async with session_factory.begin() as session:
        item = await session.get(EventAssessment, assessment_id, with_for_update=True)
        if item is None or item.status not in {"unknown", "assessing"}:
            raise ValueError("Assessment has no unresolved reservation")
        budget = await session.get(
            ResearchBudget, (item.budget_period, "research"), with_for_update=True
        )
        budget.reserved_usd -= item.reserved_usd
        budget.spent_usd += settled_cost
        item.cost_usd, item.reserved_usd = settled_cost, ZERO
        item.request_id, item.last_error = request_id, "reconciled"
        item.result = {"reconciliation_note": note}
        item.assessed_at, item.status = datetime.now(UTC), "failed"
