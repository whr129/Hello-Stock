"""Disposable PostgreSQL bridge between recording a vote and simulated private controls."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
from secrets import token_urlsafe
from typing import Literal

from sqlalchemy import Connection, select, text

from . import models
from .approval import Vote, passes_vote
from .delivery import Preview, PrivateInbox, outbox
from .publication import Packet, _latest, owner_action, replay_vote
from .writer import fingerprint, lock

type Action = Literal["pause", "resume", "revert", "restore"]


def _serialize(conn: Connection) -> None:
    if conn.scalar(text("SELECT current_database()")) != "news_agent_alert_tests":
        raise PermissionError("disposable recorded controls only")
    lock(conn)


def stage_notice(
    conn: Connection, inbox: PrivateInbox, mechanism: str, *, now: datetime, expires: datetime
) -> str | None:
    """Pin supporting passage IDs, never an editable article or private model data."""
    _serialize(conn)
    theme = _latest(conn, mechanism)
    if theme.status != "approved" or not conn.scalar(
        select(models.notices.c.mechanism).where(
            models.notices.c.mechanism == mechanism, models.notices.c.status == "pending"
        )
    ):
        return None
    support = conn.execute(
        text("""
        SELECT DISTINCT ON (s.event_id) s.event_id, f.ref
        FROM discovery_read_support s JOIN discovery_read_facts f ON f.event_id=s.event_id
        WHERE s.mechanism=:name AND s.revision=:version AND f.stance <> 'reprint'
        ORDER BY s.event_id,f.ref
    """),
        dict(name=mechanism, version=theme.revision),
    ).all()
    if len(support) != 3:
        return None
    return inbox.stage_approval(
        conn, theme, tuple(x.ref for x in support), now=now, expires=expires
    )


def claim_notice(
    conn: Connection, inbox: PrivateInbox, now: datetime, *, quiet: bool = False
) -> Preview | None:
    """Check current grants and suspension status in the same writer transaction."""
    _serialize(conn)
    last = conn.scalar(
        select(models.actions.c.action)
        .where(models.actions.c.action.in_(["pause", "resume"]))
        .order_by(models.actions.c.generation.desc())
        .limit(1)
    )
    if last == "pause":
        return None

    def authorized(payload: dict) -> bool:
        refs = {ref for group in payload["refs"].values() for ref in group}
        mechanism = next(iter(payload["refs"]))
        current = _latest(conn, mechanism)
        if (
            current.status != "approved"
            or current.revision != payload["version"]
            or current.evidence_digest != payload["digest"]
            or len(refs) != 3
        ):
            return False
        allowed = conn.scalars(
            text("SELECT DISTINCT ref FROM discovery_read_facts WHERE ref = ANY(:refs)"),
            dict(refs=list(refs)),
        )
        return set(allowed) == refs

    return inbox.claim(conn, now, revalidate=authorized, quiet=quiet, approvals_only=True)


def _receipt(
    conn: Connection,
    inbox: PrivateInbox,
    sender: int,
    chat: int,
    message: int,
) -> tuple[str, dict, str]:
    inbox.authorize(sender, chat)
    _serialize(conn)
    row = inbox._receipt(conn, sender, chat, message)
    if row["channel"] != "approval":
        raise PermissionError("approval receipt required")
    return row["id"], row["payload"], row["period"]


def _vote_id(packet: Packet | None, vote: Vote | None, mechanism: str, version: int) -> str:
    if (
        packet is None
        or vote is None
        or packet.version != version
        or packet.proposal.mechanism != mechanism
        or not packet.eligibility.eligible
        or not passes_vote(vote)
    ):
        raise ValueError("fresh revalidation required")
    return fingerprint(packet.key, packet.requested_at.isoformat(), str(asdict(vote)))


def issue_control(
    conn: Connection,
    inbox: PrivateInbox,
    *,
    sender: int,
    chat: int,
    message: int,
    action: Action,
    now: datetime,
    packet: Packet | None = None,
    vote: Vote | None = None,
) -> str:
    """Build a single-use simulated Telegram button. Only its digest is saved."""
    key, payload, mechanism = _receipt(conn, inbox, sender, chat, message)
    theme = _latest(conn, mechanism)
    if action not in {"pause", "resume", "revert", "restore"}:
        raise ValueError("unknown action")
    decision = None
    if action == "restore":
        if theme.status != "suspended":
            raise ValueError("not suspended")
        decision = _vote_id(packet, vote, mechanism, theme.revision)
    if action == "revert" and (payload["version"] != theme.revision or theme.status != "approved"):
        raise ValueError("stale approval")
    token = token_urlsafe(24)
    buttons = payload.setdefault("buttons", {})
    buttons[action] = dict(
        token=fingerprint(token),
        version=theme.revision,
        epoch=inbox._state(conn)["epoch"],
        decision=decision,
        issued=now.isoformat(),
    )
    conn.execute(outbox.update().where(outbox.c.id == key).values(payload=payload))
    return token


def use_control(
    conn: Connection,
    inbox: PrivateInbox,
    *,
    sender: int,
    chat: int,
    message: int,
    token: str,
    now: datetime,
    packet: Packet | None = None,
    vote: Vote | None = None,
) -> str:
    key, payload, mechanism = _receipt(conn, inbox, sender, chat, message)
    buttons = payload.get("buttons", {})
    action = next((a for a, b in buttons.items() if b["token"] == fingerprint(token)), None)
    if not action:
        raise PermissionError("unknown or consumed control")
    button = buttons[action]
    issued = datetime.fromisoformat(button["issued"])
    state = inbox._state(conn)
    version = _latest(conn, mechanism).revision
    if (
        button["version"] != version
        or state["epoch"] != button["epoch"]
        or not issued <= now < issued + timedelta(minutes=15)
    ):
        raise ValueError("stale control")
    if action == "restore" and _vote_id(packet, vote, mechanism, version) != button["decision"]:
        raise ValueError("different revalidation decision")
    del buttons[action]
    conn.execute(outbox.update().where(outbox.c.id == key).values(payload=payload))
    if action == "restore":
        assert packet is not None
        return replay_vote(
            conn,
            packet,
            vote,
            now,
            restore_key=packet.key,
            restore_owner=(inbox.owner, sender, chat),
        )
    owner_action(
        conn,
        owner=inbox.owner,
        sender=sender,
        chat=chat,
        mechanism=mechanism,
        action=action,
        now=now,
        expected=version,
    )
    if action in ("pause", "resume"):
        inbox.configure(
            conn,
            sender=sender,
            chat=chat,
            enabled=frozenset(state["enabled"]),
            paused=action == "pause",
        )
    return action
