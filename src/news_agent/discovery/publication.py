"""PostgreSQL replay of recorded proposals and votes. No provider or delivery client."""

from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import Connection, select, text

from news_agent.alerts.decision import JevDecision
from news_agent.discovery import models as db
from news_agent.discovery.approval import (
    Eligibility,
    Proposal,
    Support,
    Theme,
    Vote,
    decide,
    valid_vote,
)
from news_agent.discovery.exposure import conflicting_subject
from news_agent.discovery.writer import fingerprint, lock, publish


@dataclass(frozen=True)
class Packet:
    product: str
    proposal: Proposal
    eligibility: Eligibility
    version: int
    requested_at: datetime
    pause_epoch: int

    @property
    def key(self) -> str:
        return fingerprint(self.proposal.mechanism, str(self.version), self.eligibility.digest)


def _latest(conn: Connection, mechanism: str) -> Theme:
    row = (
        conn.execute(
            select(db.themes)
            .where(db.themes.c.mechanism == mechanism)
            .order_by(db.themes.c.revision.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if not row:
        return Theme(mechanism)
    return Theme(mechanism, row["revision"], row["status"], row["digest"])


def _append(conn: Connection, current: Theme, generation: int, reason: str) -> str:
    identity = fingerprint(current.mechanism, str(current.revision))
    conn.execute(
        db.themes.insert().values(
            id=identity,
            generation=generation,
            mechanism=current.mechanism,
            revision=current.revision,
            status=current.status,
            digest=current.evidence_digest,
            reason=reason,
            policy="preview-v1",
        )
    )
    return identity


def _suspend(conn: Connection, theme: Theme, generation: int, reason: str) -> None:
    if theme.status != "approved":
        return
    identity = _append(conn, theme.suspend(reason), generation, reason)
    previous = fingerprint(theme.mechanism, str(theme.revision))
    conn.execute(
        text("""INSERT INTO discovery_theme_events
        SELECT :id, event_id,field,stance FROM discovery_theme_events WHERE theme_id=:prior"""),
        {"id": identity, "prior": previous},
    )
    conn.execute(
        db.notices.update()
        .where(db.notices.c.mechanism == theme.mechanism, db.notices.c.status == "pending")
        .values(status="cancelled")
    )


def invalidate(conn: Connection, event_id: str, generation: int, reason: str) -> None:
    """Run inside the capture transaction before the next read becomes possible."""
    links = conn.execute(
        select(db.themes.c.mechanism, db.themes.c.revision)
        .join(db.support, db.support.c.theme_id == db.themes.c.id)
        .where(db.support.c.event_id == event_id)
    ).all()
    for mechanism, version in links:
        theme = _latest(conn, mechanism)
        if version == theme.revision:
            _suspend(conn, theme, generation, reason)


def revoke(conn: Connection, source: str, now: datetime) -> None:
    generation = publish(conn, now, "revocation")
    conn.execute(db.policies.update().where(db.policies.c.source == source).values(enabled=False))
    for ref in conn.scalars(
        text("""
        SELECT DISTINCT l.event_id FROM discovery_event_evidence l
        JOIN discovery_passages p ON p.id=l.passage
        JOIN discovery_article_revisions a ON a.id=p.article_id
        JOIN discovery_source_policies s ON s.id=a.policy WHERE s.source=:source
    """),
        dict(source=source),
    ):
        invalidate(conn, ref, generation, "access")


def owner_action(
    conn: Connection,
    *,
    owner: int,
    sender: int,
    chat: int,
    mechanism: str,
    now: datetime,
    action: Literal["revert", "pause", "resume"],
    expected: int,
) -> None:
    if not owner > 0 or sender != owner or chat != owner:
        raise PermissionError("private owner required")
    lock(conn)
    current = _latest(conn, mechanism)
    if expected != current.revision or action not in {"revert", "pause", "resume"}:
        raise ValueError("stale action")
    generation = publish(conn, now, "owner")
    if action == "revert":
        if current.status != "approved":
            raise ValueError("not active")
        _suspend(conn, current, generation, "reverted")
    conn.execute(
        db.actions.insert().values(
            id=fingerprint(str(generation), action),
            action=action,
            version=expected,
            generation=generation,
            mechanism=mechanism,
        )
    )


def _observations(conn: Connection, product: str, mechanism: str, now: datetime) -> list[Support]:
    # Replace revisions before filtering. Never count mirrors, imported history or news.
    query = text("""
        WITH current AS (
          SELECT DISTINCT ON (event) e.*, g.known_at
          FROM discovery_event_revisions e JOIN discovery_generations g ON g.id=e.generation
          WHERE g.known_at<=:now ORDER BY event,revision DESC
        ), origins AS (
          -- A rewording on another feed cannot erase gaps on the original one.
          SELECT h.event, a.policy, min(h.generation) AS first_generation
          FROM discovery_event_revisions h
          JOIN discovery_generations g ON g.id=h.generation
          JOIN discovery_event_evidence l ON l.event_id=h.id
          JOIN discovery_passages p ON p.id=l.passage
          JOIN discovery_article_revisions a ON a.id=p.article_id
          WHERE g.known_at<=:now AND h.product=:product AND NOT a.imported
            AND l.field='action' AND l.stance<>'reprint'
          GROUP BY h.event, a.policy
        )
        SELECT e.id,e.revision,e.commitment,e.action,e.known_at,a.published_at,
               a.origin,s.issuer,m.parent,m.ticker,m.aliases,p.excerpt,
               NOT EXISTS (
                   SELECT FROM origins o
                   JOIN discovery_coverage_intervals gap ON gap.policy=o.policy
                   JOIN discovery_generations gg ON gg.id=gap.generation
                   WHERE o.event=e.event AND NOT gap.complete
                     AND gap.generation>=o.first_generation
                     AND gg.known_at<=:now AND NOT coalesce((
                         SELECT range_agg(tstzrange(fix.start_at,fix.end_at))
                                @> tstzrange(gap.start_at,gap.end_at)
                         FROM discovery_coverage_intervals fix
                         JOIN discovery_generations fg ON fg.id=fix.generation
                         WHERE fix.policy=gap.policy AND fix.complete
                           AND fix.generation>gap.generation AND fg.known_at<=:now
                     ),false)
               ) AS coverage_intact
        FROM current e JOIN discovery_event_evidence l ON l.event_id=e.id
        JOIN discovery_passages p ON p.id=l.passage
        JOIN discovery_article_revisions a ON a.id=p.article_id
        JOIN discovery_source_policies s ON s.id=a.policy
        JOIN discovery_roster_members m ON m.roster=s.roster AND m.issuer=s.issuer
        WHERE l.field='action' AND l.stance<>'reprint' AND e.product=:product
          AND e.validity='active' AND NOT a.imported AND s.enabled AND m.status='verified'
          AND s.valid_from<=:now AND s.expires>:now
          AND s.uses ?& ARRAY['model','quote','index','store']
          AND length(p.excerpt) BETWEEN 1 AND least(2000,s.quote_limit)
          AND s.roster=(SELECT id FROM discovery_rosters ORDER BY generation DESC LIMIT 1)
          AND a.precision='instant' AND a.published_at>=:now - interval '30 days'
          AND e.action NOT IN ('trial','guidance')
        ORDER BY e.id LIMIT 101
    """)
    return [
        Support(
            r.id,
            r.issuer,
            r.commitment,
            r.origin,
            mechanism,
            r.published_at,
            r.known_at,
            revision=r.revision,
            permitted=r.coverage_intact,
            parent_id=r.parent,
            cited=not conflicting_subject(r.excerpt, r.issuer, r.ticker, r.aliases or []),
            contradicts=r.action in {"cancellation", "delay", "correction"},
        )
        for r in conn.execute(query, dict(product=product, now=now))
    ]


def prepare(
    conn: Connection, product: str, mechanism: str, now: datetime, proposal: Proposal | None = None
) -> Packet:
    """Bind a recorded proposal to a trusted mechanism name and the full input census."""
    events = _observations(conn, product, mechanism, now)
    if proposal is None:
        # Deterministic fixture generator. It has no authority to approve anything.
        proposal = Proposal(
            mechanism,
            tuple(e.event_id for e in events if not e.contradicts),
            tuple(e.event_id for e in events if e.contradicts),
        )
    if proposal.mechanism != mechanism:
        raise ValueError("unrecognized mechanism")
    eligibility = proposal.check(events, now)
    if eligibility.eligible:
        # This replay groups by product. Until a reviewed split exists, a different
        # label for this same group cannot create a new notice or evade a lock.
        competing = conn.scalar(
            text("""
                SELECT EXISTS (
                    SELECT 1 FROM discovery_theme_revisions t
                    JOIN discovery_theme_events l ON l.theme_id=t.id
                    JOIN discovery_event_revisions e ON e.id=l.event_id
                    WHERE t.mechanism<>:mechanism
                      AND t.status IN ('approved','suspended')
                      AND (lower(e.product)=lower(:product)
                        OR lower(trim(t.mechanism))=lower(trim(:mechanism)))
                )
            """),
            {"mechanism": mechanism, "product": product},
        )
        if competing:
            eligibility = Eligibility(False, "ambiguous_mechanism", (), "", mechanism)
    epoch = conn.scalar(
        select(db.actions.c.generation)
        .where(db.actions.c.action.in_(["pause", "resume"]))
        .order_by(db.actions.c.generation.desc())
        .limit(1)
    )
    return Packet(
        product, proposal, eligibility, _latest(conn, mechanism).revision, now, epoch or 0
    )


def replay_vote(
    conn: Connection,
    packet: Packet,
    vote: Vote | None,
    now: datetime,
    *,
    preview_notice: bool = False,
    restore_key: str | None = None,
    restore_owner: tuple[int, int, int] | None = None,
) -> str:
    """Disposable-only replay. Restore confirmation must name a fresh, exact evidence packet."""
    if conn.scalar(text("SELECT current_database()")) != "news_agent_alert_tests":
        raise PermissionError("only disposable recorded votes")
    return _apply_vote(
        conn,
        packet,
        vote,
        now,
        preview_notice=preview_notice,
        restore_key=restore_key,
        restore_owner=restore_owner,
    )


def _apply_vote(
    conn: Connection,
    packet: Packet,
    vote: Vote | None,
    now: datetime,
    *,
    preview_notice: bool = False,
    restore_key: str | None = None,
    restore_owner: tuple[int, int, int] | None = None,
) -> str:
    """Caller holds the writer lease and has authenticated the vote and any restoration."""
    name = packet.proposal.mechanism
    lock(conn)
    current = _latest(conn, name)
    latest = prepare(conn, packet.product, name, now, packet.proposal)
    if (
        latest.version != packet.version
        or packet.requested_at > now
        or not packet.eligibility.eligible
        or latest.eligibility != packet.eligibility
    ):
        return "stale_or_ineligible"
    pause = conn.scalar(
        select(db.actions.c.action)
        .where(db.actions.c.action.in_(["pause", "resume"]))
        .order_by(db.actions.c.generation.desc())
        .limit(1)
    )
    if pause == "pause" or latest.pause_epoch != packet.pause_epoch:
        return "paused"
    if current.status == "suspended" and (
        packet.key != restore_key
        or not restore_owner
        or len(set(restore_owner)) != 1
        or restore_owner[0] <= 0
    ):
        return "locked"
    if conn.scalar(select(db.decisions.c.id).where(db.decisions.c.id == packet.key)):
        return "already_decided"
    result = decide(
        current,
        latest.eligibility,
        vote=vote,
        expected_revision=packet.version,
        expected_digest=packet.eligibility.digest,
        restore=restore_key is not None,
        opted_in=preview_notice,
    )
    if vote is None or not valid_vote(vote):
        return result.reason
    gen = publish(conn, now, "decision")
    conn.execute(
        db.decisions.insert().values(
            id=packet.key,
            generation=gen,
            mechanism=name,
            digest=latest.eligibility.digest,
            model=vote.model,
            vote=asdict(vote),
        )
    )
    if result.theme == current:
        return result.reason
    theme_id = _append(conn, result.theme, gen, result.reason)
    for event_id in result.theme.support:
        conn.execute(
            db.support.insert().values(
                theme_id=theme_id, event_id=event_id, field="action", stance="support"
            )
        )
        issuer, role = conn.execute(
            select(db.participants.c.issuer, db.participants.c.role).where(
                db.participants.c.event_id == event_id
            )
        ).one()
        conn.execute(
            db.exposure.insert().values(
                theme_id=theme_id,
                event_id=event_id,
                issuer=issuer,
                field="product",
                role=role,
                disclosed=True,
                risk="A specific customer link is unconfirmed.",
                question="Does the milestone translate into recurring revenue?",
            )
        )
    if result.notice:
        conn.execute(db.notices.insert().values(mechanism=name, generation=gen, status="pending"))
    return result.reason


def replay_assessment(
    conn: Connection, event_id: str, decision: "JevDecision", now: datetime
) -> None:
    """Record a validated fixture result for exactly one permitted event revision."""
    from news_agent.v2.scoring import PROMPT_VERSION, validated_materiality

    if conn.scalar(text("SELECT current_database()")) != "news_agent_alert_tests":
        raise PermissionError("only disposable recorded assessments")
    value, _ = validated_materiality(decision)
    lock(conn)
    allowed = conn.scalar(
        text("""
            SELECT EXISTS (
                SELECT 1 FROM discovery_read_facts f
                JOIN discovery_passages x ON x.id=f.ref
                JOIN discovery_article_revisions a ON a.id=x.article_id
                JOIN discovery_source_policies p ON p.id=a.policy
                WHERE f.event_id=:event AND f.stance='support' AND NOT f.superseded
                AND f.known_at<=:at AND p.uses ? 'model'
                AND p.valid_from<=:at AND p.expires>:at
            )
        """),
        dict(event=event_id, at=now),
    )
    if not allowed:
        raise PermissionError("event unavailable for assessment")
    gen = publish(conn, now, "fixture-assessment")
    conn.execute(
        db.assessments.insert().values(
            event_id=event_id, generation=gen, policy=PROMPT_VERSION, materiality=value
        )
    )
