"""Private delivery rehearsal, deliberately disconnected from any live transport.

Pass a transaction-bound connection, including through AsyncConnection.run_sync.
Commit a claim before simulating I/O. A missing receipt remains *unknown* across
restarts. The application owner must explicitly resolve that attempt.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy import Connection, select

from news_agent.storage.models import Base

from .approval import Theme, Transition
from .reports import Report, ReportRequest

owners = sa.Table(
    "discovery_preview_owners",
    Base.metadata,
    sa.Column("owner", sa.BigInteger(), primary_key=True, autoincrement=False),
    sa.Column("paused", sa.Boolean(), nullable=False),
    sa.Column("epoch", sa.Integer(), nullable=False),
    sa.Column("enabled", sa.JSON(), nullable=False),
    sa.Column("reviewed_at", sa.DateTime(timezone=True)),
    sa.CheckConstraint("owner > 0 AND epoch >= 0"),
)
outbox = sa.Table(
    "discovery_outbox",
    Base.metadata,
    sa.Column("id", sa.Text(), primary_key=True),
    sa.Column(
        "owner", sa.BigInteger(), sa.ForeignKey("discovery_preview_owners.owner"), nullable=False
    ),
    sa.Column("channel", sa.Text(), nullable=False),
    sa.Column("period", sa.Text(), nullable=False),
    sa.Column("priority", sa.Integer(), nullable=False),
    sa.Column("payload", sa.JSON(), nullable=False),
    sa.Column("due", sa.DateTime(timezone=True), nullable=False),
    sa.Column("expires", sa.DateTime(timezone=True), nullable=False),
    sa.Column("status", sa.Text(), nullable=False),
    sa.Column("attempt", sa.Text()),
    sa.Column("epoch", sa.Integer(), nullable=False),
    sa.CheckConstraint("channel IN ('approval', 'daily', 'weekly')"),
    sa.CheckConstraint("status IN ('queued', 'unknown', 'confirmed', 'cancelled')"),
    sa.UniqueConstraint("owner", "channel", "period"),
)
sa.Index(
    "ix_discovery_preview_due", outbox.c.owner, outbox.c.status, outbox.c.priority, outbox.c.due
)
receipts = sa.Table(
    "discovery_receipts",
    Base.metadata,
    sa.Column("id", sa.Text(), sa.ForeignKey("discovery_outbox.id"), primary_key=True),
    sa.Column("owner", sa.BigInteger(), nullable=False),
    sa.Column("message", sa.BigInteger(), nullable=False),
    sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
    sa.UniqueConstraint("owner", "message"),
)
review_periods = sa.Table(
    "discovery_review_periods",
    Base.metadata,
    sa.Column("owner", sa.BigInteger(), primary_key=True),
    sa.Column("period", sa.Text(), primary_key=True),
    sa.Column("id", sa.Text(), sa.ForeignKey("discovery_outbox.id"), nullable=False),
)
ratings = sa.Table(
    "discovery_ratings",
    Base.metadata,
    sa.Column("id", sa.Text(), sa.ForeignKey("discovery_receipts.id"), primary_key=True),
    sa.Column("item", sa.Text(), primary_key=True),
    sa.Column("kind", sa.Text(), primary_key=True),
    sa.Column("label", sa.Text(), nullable=False),
)


@dataclass(frozen=True)
class Preview:
    intent: str
    attempt: str
    text: str


@dataclass(frozen=True)
class PrivateInbox:
    """One authenticated private owner. All mutations serialize on that owner's row."""

    owner: int

    def authorize(self, sender: int, chat: int) -> None:
        if not (self.owner > 0 and sender == chat == self.owner):
            raise PermissionError("private owner required")

    def _state(self, db: Connection) -> sa.RowMapping:
        return (
            db.execute(select(owners).where(owners.c.owner == self.owner).with_for_update())
            .mappings()
            .one()
        )

    def configure(
        self,
        db: Connection,
        *,
        sender: int,
        chat: int,
        enabled: frozenset[str] = frozenset(),
        paused: bool = False,
    ) -> None:
        """Explicit private operator control. Resume requires rechecking every queued item."""
        self.authorize(sender, chat)
        if not enabled <= {"approval", "daily", "weekly"}:
            raise ValueError("invalid discovery channel")
        values = {"enabled": sorted(enabled), "paused": paused}
        updated = db.execute(
            owners.update()
            .where(owners.c.owner == self.owner)
            .values(**values, epoch=owners.c.epoch + 1)
        )
        if not updated.rowcount:
            db.execute(owners.insert().values(owner=self.owner, epoch=0, **values))

    def _stage(
        self,
        db: Connection,
        *,
        channel: str,
        period: str,
        payload: dict,
        priority: int,
        now: datetime,
        expires: datetime,
        months: dict[str, str] | None = None,
    ) -> str | None:
        if now.utcoffset() is None or expires.utcoffset() is None or expires <= now:
            raise ValueError("invalid preview validity")
        state = self._state(db)
        if state["paused"] or channel not in state["enabled"]:
            return None
        existing = db.scalar(
            select(outbox.c.id).where(
                outbox.c.owner == self.owner, outbox.c.period == period, outbox.c.channel == channel
            )
        )
        if existing:
            return None
        pending = {}
        if months:
            used = set(
                db.scalars(
                    select(review_periods.c.period).where(review_periods.c.owner == self.owner)
                )
            )
            pending = {k: v for k, v in months.items() if k not in used}
            payload["text"] = "\n".join([payload["text"], *pending.values()])
        if not payload["text"] or len(payload["text"]) > 4096:
            return None
        key = uuid4().hex
        db.execute(
            outbox.insert().values(
                id=key,
                owner=self.owner,
                channel=channel,
                period=period,
                priority=priority,
                payload=payload,
                due=now,
                expires=expires,
                status="queued",
                epoch=state["epoch"],
            )
        )
        for month in pending:
            db.execute(review_periods.insert().values(owner=self.owner, period=month, id=key))
        return key

    def notice(
        self, db: Connection, transition: Transition, *, now: datetime, expires: datetime
    ) -> str | None:
        theme = transition.theme
        if not (
            transition.notice and theme.status == "approved" and transition.reason == "approved"
        ):
            return None
        return self.stage_approval(db, theme, theme.support, now=now, expires=expires)

    def stage_approval(
        self,
        db: Connection,
        theme: Theme,
        references: tuple[str, ...],
        *,
        now: datetime,
        expires: datetime,
    ) -> str | None:
        if theme.status != "approved" or len(set(references)) != 3 or not theme.evidence_digest:
            return None
        text = (
            f"{theme.mechanism} · Three independent issuers and a qualifying vote. "
            "The commercial outcome remains uncertain. Review evidence · Revert · Pause all"
        )
        return self._stage(
            db,
            channel="approval",
            period=theme.mechanism,
            priority=1,
            now=now,
            expires=expires,
            payload={
                "text": text,
                "refs": {theme.mechanism: list(references)},
                "version": theme.revision,
                "digest": theme.evidence_digest,
            },
        )

    def summary(
        self,
        db: Connection,
        request: ReportRequest,
        report: Report,
        *,
        expires: datetime,
        weekly: str = "",
        monthly: dict[str, str] | None = None,
        zone: str = "America/New_York",
    ) -> str | None:
        """Bind private quality sections only after the public skill has finished."""
        partial = report.status == "partial" and bool(report.corrections) and not report.items
        if request.trigger != "scheduled" or (report.status != "complete" and not partial):
            return None
        if partial:
            weekly, monthly = "", None
        local = request.end.astimezone(ZoneInfo(zone))
        state = self._state(db)
        channel = "weekly" if request.skill == "weekly-review" else "daily"
        if channel == "daily":
            if local.weekday() == 0 and "weekly" in state["enabled"] and not partial:
                return None
            if weekly or monthly:
                raise ValueError("weekly attachments only")
        attachments = {
            month: text
            for month, text in sorted((monthly or {}).items())
            if text
            and datetime.strptime(month, "%Y-%m").strftime("%Y-%m") == month
            and month < local.strftime("%Y-%m")
        }
        cards = report.corrections + report.items
        refs = {row["id"]: row["refs"] for row in cards}
        if len(refs) != len(cards):
            raise ValueError("ambiguous item references")
        text = "\n".join(section for section in [report.text if cards else "", weekly] if section)
        return self._stage(
            db,
            channel=channel,
            period=local.date().isoformat(),
            now=request.end,
            expires=expires,
            priority=0 if report.corrections else 2,
            payload={
                "text": text,
                "refs": refs,
                "policy": report.policy,
                "partial": partial,
                "fallback": report.fallback,
                "skill_digest": report.skill_digest,
                "zone": zone,
                "start": request.start.isoformat(),
                "cutoff": request.end.isoformat(),
            },
            months=attachments,
        )

    def cancel(self, db: Connection, intent: str) -> None:
        """No recall of confirmed or ambiguous attempts. Release only unattempted months."""
        self._state(db)
        cancelled = db.execute(
            outbox.update()
            .where(outbox.c.owner == self.owner, outbox.c.id == intent, outbox.c.status == "queued")
            .values(status="cancelled")
        )
        if cancelled.rowcount:
            db.execute(review_periods.delete().where(review_periods.c.id == intent))

    def claim(
        self,
        db: Connection,
        now: datetime,
        *,
        revalidate: Callable[[dict], bool],
        quiet: bool = False,
        approvals_only: bool = False,
    ) -> Preview | None:
        """Reserve an attempt. No real transport exists. Treat every lost ack as unknown."""
        state = self._state(db)
        if state["paused"] or quiet:
            return None
        enabled = set(state["enabled"])
        if approvals_only:
            enabled.intersection_update({"approval"})
        candidates = db.execute(
            select(outbox)
            .where(
                outbox.c.owner == self.owner,
                outbox.c.status == "queued",
                outbox.c.due <= now,
                outbox.c.channel.in_(enabled),
            )
            .order_by(outbox.c.priority, outbox.c.due, outbox.c.id)
            .with_for_update()
        ).mappings()
        for candidate in candidates:
            intent = candidate["id"]
            payload = candidate["payload"]
            if (
                not db.scalar(
                    select(outbox.c.id).where(outbox.c.id == intent, outbox.c.expires > now)
                )
                or revalidate(payload) is not True
            ):
                self.cancel(db, intent)
                continue
            # Recheck the pause epoch after all work, including a mock veto racing the claim.
            if self._state(db)["epoch"] != state["epoch"]:
                return None
            attempt = uuid4().hex
            changed = db.execute(
                outbox.update()
                .where(outbox.c.id == intent, outbox.c.status == "queued")
                .values(status="unknown", attempt=attempt, epoch=state["epoch"])
            )
            if changed.rowcount:
                return Preview(intent, attempt, payload["text"])
        return None

    def reconcile(
        self,
        db: Connection,
        preview: Preview,
        *,
        now: datetime,
        message: int | None = None,
        known_unsent: bool = False,
    ) -> bool:
        """Resolve exactly one outstanding attempt using a simulated provider receipt."""
        self._state(db)
        if (known_unsent and message is not None) or (
            not known_unsent and (message is None or message <= 0)
        ):
            return False
        query = outbox.update().where(
            outbox.c.owner == self.owner,
            outbox.c.id == preview.intent,
            outbox.c.attempt == preview.attempt,
            outbox.c.status == "unknown",
        )
        if known_unsent:
            return bool(
                db.execute(query.values(status="queued", due=now + timedelta(minutes=1))).rowcount
            )
        if not db.execute(query.values(status="confirmed")).rowcount:
            return False
        db.execute(
            receipts.insert().values(
                id=preview.intent, owner=self.owner, message=message, confirmed_at=now
            )
        )
        return True

    def baseline(
        self, db: Connection, channel: Literal["daily", "weekly"], *, zone: str = "America/New_York"
    ) -> datetime | None:
        """A scheduled comparison advances only with the matching confirmed receipt."""
        payloads = db.scalars(
            select(outbox.c.payload)
            .join(receipts)
            .where(
                receipts.c.owner == self.owner,
                outbox.c.owner == self.owner,
                outbox.c.channel == channel,
                outbox.c.status == "confirmed",
            )
        )
        return max(
            (
                datetime.fromisoformat(payload["cutoff"])
                for payload in payloads
                if payload.get("zone") == zone and not payload.get("partial")
            ),
            default=None,
        )

    def _receipt(self, db: Connection, sender: int, chat: int, message: int) -> sa.RowMapping:
        self.authorize(sender, chat)
        self._state(db)
        row = (
            db.execute(
                select(outbox.c.id, outbox.c.payload, outbox.c.channel, outbox.c.period)
                .join(receipts)
                .where(
                    receipts.c.owner == self.owner,
                    outbox.c.owner == self.owner,
                    outbox.c.status == "confirmed",
                    receipts.c.message == message,
                )
            )
            .mappings()
            .one_or_none()
        )
        if not row:
            raise PermissionError("unknown private receipt")
        return row

    def followup(
        self,
        db: Connection,
        *,
        sender: int,
        chat: int,
        message: int,
        start: datetime,
        end: datetime,
        item: str | None = None,
    ) -> ReportRequest:
        """Resolve *only* saved references. The exact tool rechecks current permission."""
        refs = self._receipt(db, sender, chat, message)["payload"]["refs"]
        if item is None and len(refs) == 1:
            item = next(iter(refs))
        return ReportRequest(
            skill="research-followup", start=start, end=end, references=refs.get(item, ())
        )

    def rate(
        self,
        db: Connection,
        *,
        sender: int,
        chat: int,
        message: int,
        item: str,
        label: str,
    ) -> bool:
        row = self._receipt(db, sender, chat, message)
        if item not in row["payload"]["refs"] or label not in {
            "useful",
            "already_knew",
            "irrelevant",
            "factual_error",
        }:
            return False
        kind = "error" if label == "factual_error" else "rating"
        if db.scalar(
            select(ratings.c.id).where(
                ratings.c.id == row["id"], ratings.c.item == item, ratings.c.kind == kind
            )
        ):
            return False
        db.execute(ratings.insert().values(id=row["id"], item=item, kind=kind, label=label))
        return True

    def save_review(self, db: Connection, *, sender: int, chat: int, at: datetime) -> None:
        self.authorize(sender, chat)
        if at.utcoffset() is None:
            raise ValueError("missing review timezone")
        self._state(db)
        db.execute(owners.update().where(owners.c.owner == self.owner).values(reviewed_at=at))
