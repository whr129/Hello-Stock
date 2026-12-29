"""Prepared automatic approval boundary. No scheduler, credentials or notification transport."""

from datetime import datetime

from news_agent.discovery.budget import ProviderBudget
from news_agent.discovery.ownership import acquire_lease
from news_agent.discovery.proposal_contracts import approval_request, parse_vote
from news_agent.discovery.proposals import Clock, Recording, Sessions, _group
from news_agent.discovery.provider import Pricing, call_provider
from news_agent.discovery.publication import _apply_vote, prepare
from news_agent.v2.scoring import input_digest


async def approve_product(
    sessions: Sessions,
    product: str,
    *,
    expected_epoch: int,
    pricing: Pricing,
    respond: Recording,
    clock: Clock,
    budget: ProviderBudget | None = None,
) -> str:
    """Approve one eligible mechanism under the activated private writer, without notices.

    Activation requires a trusted caller supplying reviewed pricing and a no-retry
    transport. No production entrypoint invokes this function yet.
    """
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
                "gaps": ["Primary disclosures only. Archive completeness is unverified."],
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
