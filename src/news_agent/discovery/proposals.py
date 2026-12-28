"""One unscheduled, disposable discovery pass using injected offline recordings only."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Connection, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from news_agent.discovery import models as db
from news_agent.discovery.budget import Attempt, FixtureBudget, reserve_fixture, settle_fixture
from news_agent.discovery.proposal_contracts import (
    Request,
    approval_request,
    decode,
    generation_request,
    parse_proposal,
    parse_vote,
)
from news_agent.discovery.publication import _latest, prepare, replay_vote
from news_agent.discovery.writer import lock
from news_agent.v2.scoring import input_digest

type Sessions = async_sessionmaker[AsyncSession]
type Recording = Callable[[Request], Awaitable[bytes]]
type Clock = Callable[[], datetime]

# The reader view checks current rights. Also check model use, policy at cutoff,
# and the provider's actual publication time. Keep entire sentences or hold.
_ALLOWED = """
    FROM discovery_read_facts f
    JOIN discovery_passages x ON x.id=f.ref
    JOIN discovery_article_revisions a ON a.id=x.article_id
    JOIN discovery_source_policies p ON p.id=a.policy
    WHERE NOT f.superseded AND f.stance <> 'reprint'
      AND p.uses ? 'model' AND p.valid_from<=:at AND p.expires>:at
      AND p.roster=(SELECT id FROM discovery_rosters ORDER BY generation DESC LIMIT 1)
      AND f.issuer IS NOT NULL AND f.precision='instant'
      AND f.known_at<=:at AND f.observed_at<=:at
      AND f.published_at BETWEEN :at - interval '30 days' AND :at
      AND f.action NOT IN ('trial','guidance')
"""
_MILESTONES = {
    "order": "orders",
    "shipment": "shipments",
    "commissioning": "commissioning",
    "construction": "construction",
    "backlog": "backlog",
    "revenue": "recognized revenue",
}


@dataclass(frozen=True)
class _Group:
    product: str
    events: list[dict]
    changes: tuple[str, ...]
    permissions: str
    epoch: int
    version: int

    def state(self, at: datetime) -> dict:
        return {"product": self.product, "events": self.events, "cutoff": at.isoformat()}


def _group(conn: Connection, product: str, at: datetime) -> _Group | str:
    lock(conn)
    pause = conn.scalar(
        select(db.actions.c.action)
        .where(db.actions.c.action.in_(["pause", "resume"]))
        .order_by(db.actions.c.generation.desc())
        .limit(1)
    )
    if pause == "pause":
        return "paused"
    if not re.fullmatch(r"[\w][\w .+/-]{0,79}", product):
        return "invalid_product"
    rows = conn.execute(
        text(
            """
            SELECT f.event_id,f.issuer,f.action,f.period,f.excerpt,f.known_at,f.published_at,
                   p.id,p.rights_ref,p.uses,p.expires,p.valid_from,p.quote_limit
        """
            + _ALLOWED
            + " AND f.product=:product ORDER BY f.event_id LIMIT 101"
        ),
        {"product": product, "at": at},
    ).all()
    if len(rows) > 100:
        return "oversized"
    actions = {r.action for r in rows}
    if not actions or actions - _MILESTONES.keys():
        return "unsupported_or_contradicted"
    # Never infer three positives by silently hiding contrary disclosures that
    # cannot be quoted, modelled or precisely dated. Inspect only their existence.
    if conn.scalar(
        text("""
        SELECT EXISTS (
          SELECT 1 FROM discovery_event_revisions e
          JOIN discovery_generations g ON g.id=e.generation
          WHERE lower(e.product)=lower(:product) AND g.known_at<=:at
            AND g.known_at>=:at - interval '30 days'
            AND (e.reason='correction' OR e.validity='withdrawn' OR e.product<>:product)
            AND NOT EXISTS (SELECT 1 FROM discovery_event_revisions n
                            JOIN discovery_generations ng ON ng.id=n.generation
                            WHERE n.event=e.event AND n.revision>e.revision AND ng.known_at<=:at)
        )
    """),
        {"product": product, "at": at},
    ):
        return "ambiguous_or_contradicted"
    events = [
        dict(
            event_id=r.event_id,
            issuer=r.issuer,
            action=r.action,
            period=r.period,
            known_at=r.known_at.isoformat(),
            published_at=r.published_at.isoformat(),
            excerpt=r.excerpt,
        )
        for r in rows
    ]
    rights = input_digest(
        {
            "rights": [
                (
                    r.id,
                    r.rights_ref,
                    r.uses,
                    r.valid_from.isoformat(),
                    r.expires.isoformat(),
                    r.quote_limit,
                )
                for r in rows
            ]
        }
    )
    # No free-form assertion reaches publication. Allow only labels entailed
    # by the cited actions, and require a separate vote on their shared meaning.
    changes = [_MILESTONES[rows[0].action] if len(actions) == 1 else "commercial milestones"]
    if all(re.search(r"\bproduction\b", r.excerpt, re.I) for r in rows):
        changes.append("production activity")
    available = []
    for change in changes:
        name = f"{product} {change}"
        packet = prepare(conn, product, name, at)
        if not packet.eligibility.eligible:
            continue
        if set(packet.proposal.supporting) != {r.event_id for r in rows}:
            return "incomplete_census"
        latest = _latest(conn, name)
        if latest.status == "suspended":
            return "locked"
        if latest.evidence_digest == packet.eligibility.digest or conn.scalar(
            select(db.decisions.c.id).where(db.decisions.c.id == packet.key)
        ):
            return "already_decided"
        available.append(change)
        epoch, version = packet.pause_epoch, packet.version
    if not available:
        return "ineligible"
    return _Group(product, events, tuple(available), rights, epoch, version)


async def _read(
    sessions: Sessions,
    respond: Recording,
    request: Request,
    attempt: Attempt,
) -> dict | str:
    # Commit the reservation before replay, then account for recoverable usage
    # even on refusals, malformed answers and stale results.
    payload = None
    cost = None
    try:
        async with asyncio.timeout(15):
            data = await respond(request)
        payload = decode(data)
        cost = request.cost(payload)
    except (ValueError, TypeError, OverflowError, OSError, RecursionError):
        pass
    finally:
        async with sessions.begin() as session:
            status = await settle_fixture(session, "evaluation", attempt, actual=cost)
    return payload if status == "settled" and payload is not None else status


async def _run(
    sessions: Sessions, product: str, clock: Clock, respond: Recording, budget: FixtureBudget
) -> str:
    async with sessions.begin() as session:
        start = clock()
        conn = await session.connection()
        group = await conn.run_sync(_group, product, start)
        if isinstance(group, str):
            return group
        try:
            request = generation_request({**group.state(start), "allowed_changes": group.changes})
        except ValueError:
            return "oversized"
        # A later poll or recovery pass alone must never trigger another charge.
        digest = input_digest({"product": product, "events": group.events})
        attempt = request.attempt(digest, group.permissions)
        status = await reserve_fixture(session, budget, attempt, worker="evaluation", now=start)
        if status != "reserved":
            return status

    payload = await _read(sessions, respond, request, attempt)
    if isinstance(payload, str):
        return payload
    try:
        proposal = parse_proposal(payload, product, group.changes)
    except (ValueError, TypeError, OverflowError, RecursionError):
        return "invalid_proposal"
    if proposal is None:
        return "abstained"

    async with sessions.begin() as session:
        at = clock()
        conn = await session.connection()
        if at < start or await conn.run_sync(_group, product, at) != group:
            return "stale"
        packet = await conn.run_sync(prepare, product, proposal.mechanism, at, proposal)
        if not packet.eligibility.eligible:
            return packet.eligibility.reason
        try:
            request = approval_request(
                {
                    **group.state(at),
                    "proposed_change": proposal.mechanism,
                    "supporting": proposal.supporting,
                    "opposing": proposal.opposing,
                    "independent": packet.eligibility.event_ids,
                    "competing_theme": None,
                    "gaps": ["Primary disclosures only. Archive completeness is unverified."],
                }
            )
        except ValueError:
            return "oversized"
        attempt = request.attempt(packet.key, group.permissions)
        status = await reserve_fixture(session, budget, attempt, worker="evaluation", now=at)
        if status != "reserved":
            return status

    payload = await _read(sessions, respond, request, attempt)
    if isinstance(payload, str):
        return payload
    try:
        vote = parse_vote(payload)
    except (ValueError, TypeError, OverflowError, RecursionError):
        return "invalid_vote"
    async with sessions.begin() as session:
        now = clock()
        conn = await session.connection()
        if now < at or await conn.run_sync(_group, product, now) != group:
            return "stale"
        return await conn.run_sync(replay_vote, packet, vote, now)


async def discover_fixture(
    sessions: Sessions,
    *,
    clock: Clock,
    respond: Recording,
    budget: FixtureBudget | None = None,
) -> list[str]:
    """Rehearse all current groups. No ticker, sector, theme or product hint."""
    if budget is None or budget.environment != "evaluation" or not budget.launch_approved:
        return ["disabled"]
    async with sessions.begin() as session:
        if (
            session.get_bind().engine.url.host not in {"localhost", "127.0.0.1"}
            or await session.scalar(text("SELECT current_database()")) != "news_agent_alert_tests"
        ):
            raise PermissionError("Only the disposable discovery database is supported")
        products = await session.scalars(
            text("SELECT DISTINCT f.product " + _ALLOWED + " ORDER BY f.product"),
            {"at": clock()},
        )
    return [await _run(sessions, p, clock, respond, budget) for p in products]
