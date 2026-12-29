"""Optional private issuer approval. No generation, messaging or implicit spending."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import Connection, select, text

from news_agent.alerts.openai_decision import _ENDPOINT, _MAX_RESPONSE_BYTES
from news_agent.discovery import models as db
from news_agent.discovery.budget import ProviderBudget
from news_agent.discovery.ownership import acquire_lease
from news_agent.discovery.proposal_contracts import Request, approval_request, parse_vote
from news_agent.discovery.proposals import Clock, Recording, Sessions, _group
from news_agent.discovery.provider import Pricing, call_provider
from news_agent.discovery.publication import _apply_vote, prepare
from news_agent.discovery.reads import _coverage
from news_agent.settings import Settings
from news_agent.v2.scoring import input_digest


class ApprovalLaunch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    approved: StrictBool
    database: str = Field(min_length=1)
    roster: str = Field(min_length=1)
    monthly_usd: Decimal = Field(gt=0, le=5)
    pricing: Pricing


async def _decide(api_key: str, request: Request) -> bytes:
    if request.path != "/v1/decisions":
        raise ValueError("Only the Decisions contract is allowed")
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
        async with client.stream(
            "POST",
            _ENDPOINT,
            headers={"Authorization": f"Bearer {api_key}"},
            json=request.body,
            timeout=12,
        ) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > _MAX_RESPONSE_BYTES:
                    raise ValueError("Approval response over size limit")
            return bytes(body)


async def approval_cycle(
    sessions: Sessions,
    settings: Settings,
    *,
    respond: Recording | None = None,
    clock: Clock | None = None,
) -> dict[str, int]:
    """One operator-pinned product. Reuse the durable ledger and never retry a request."""
    if not settings.discovery_approval_launch_json or settings.discovery_mode != "private":
        return {"disabled": 1}
    launch = ApprovalLaunch.model_validate_json(settings.discovery_approval_launch_json)
    if not launch.approved or launch.roster != settings.discovery_capture_roster:
        return {"disabled": 1}
    async with sessions() as session:
        product = (
            await session.scalars(
                select(db.bindings.c.product)
                .distinct()
                .join(db.policies)
                .where(db.policies.c.roster == launch.roster)
            )
        ).one_or_none()
    if not product:
        return {"no_enrollment": 1}

    async def send(request: Request) -> bytes:
        return await _decide(settings.openai_api_key, request)

    status = await approve_product(
        sessions,
        product,
        expected_epoch=settings.discovery_writer_epoch,
        pricing=launch.pricing,
        respond=respond or send,
        clock=clock or (lambda: datetime.now(UTC)),
        budget=ProviderBudget("production", launch.monthly_usd, True, launch.database),
        roster=launch.roster,
        zone=settings.daily_research_report_timezone,
    )
    return {status: 1}


def _current(conn: Connection, roster: str, zone: str, at: datetime, latest: datetime) -> bool:
    active = select(db.rosters.c.id).order_by(db.rosters.c.generation.desc()).limit(1)
    if conn.scalar(active) != roster:
        return False
    local = at.astimezone(ZoneInfo(zone))
    start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    if start >= at:
        return False
    generation = conn.scalar(text("SELECT generation FROM discovery_read_boundary"))
    coverage, _ = _coverage(conn, generation, at, start, at)
    if not coverage["verified"] or coverage["outages"]:
        return False
    if coverage["covered_period"] == coverage["verified"]:
        return True
    if "covered_through" not in coverage:
        return False
    through = datetime.fromisoformat(coverage["covered_through"])
    return latest <= through and at - through <= timedelta(minutes=15)


async def approve_product(
    sessions: Sessions,
    product: str,
    *,
    expected_epoch: int,
    pricing: Pricing,
    respond: Recording,
    clock: Clock,
    budget: ProviderBudget | None = None,
    roster: str | None = None,
    zone: str = "America/New_York",
) -> str:
    """Approve one eligible mechanism under the activated private writer, without notices."""
    if budget is None or budget.environment != "production" or not budget.launch_approved:
        return "disabled"
    start = clock()
    async with sessions.begin() as session:
        await acquire_lease(
            session, expected_epoch=expected_epoch, discovery_mode="private", legacy_mode="off"
        )
        conn = await session.connection()
        group = await conn.run_sync(_group, product, start)
        if isinstance(group, str):
            return group
        name = f"{product} {group.changes[0]}"
        packet = await conn.run_sync(prepare, product, name, start)
        # Stable across polls, so an unchanged evidence packet cannot be charged again.
        cutoff = max(datetime.fromisoformat(e["known_at"]) for e in group.events)
        request = approval_request(
            {
                **group.state(cutoff),
                "proposed_change": name,
                "supporting": packet.proposal.supporting,
                "opposing": packet.proposal.opposing,
                "independent": packet.eligibility.event_ids,
                "competing_theme": None,
                "gaps": ["Enrolled primary disclosures only. Wider market coverage is unknown."],
            }
        )

    async def authorize(session):
        await acquire_lease(
            session, expected_epoch=expected_epoch, discovery_mode="private", legacy_mode="off"
        )
        at = clock()
        conn = await session.connection()
        if at < start or await conn.run_sync(_group, product, at) != group:
            return None
        if roster is not None and not await conn.run_sync(_current, roster, zone, at, cutoff):
            return None
        return input_digest(
            {"rights": group.permissions, "packet": packet.key, "writer_epoch": expected_epoch}
        )

    result = await call_provider(
        sessions,
        budget=budget,
        worker="production",
        request=request,
        pricing=pricing,
        authorize=authorize,
        respond=respond,
        clock=clock,
    )
    if result.status != "settled":
        return result.status
    vote = parse_vote(result.payload)
    async with sessions.begin() as session:
        if await authorize(session) is None:
            return "stale"
        conn = await session.connection()
        return await conn.run_sync(_apply_vote, packet, vote, clock())
