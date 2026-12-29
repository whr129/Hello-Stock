"""Pure discovery policy. Apply transitions under the owner and stable mechanism locks.

Use only authorized records from the writer. Recompute eligibility at commit and
supply the version and digest saved with the original Decisions request. Actions
and explicit Restore confirmations must be authenticated outside this module.
"""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from itertools import combinations
from math import isfinite
from typing import Literal

from news_agent.alerts.openai_decision import OPENAI_DECISION_MODEL
from news_agent.v2.scoring import input_digest


@dataclass(frozen=True)
class Support:
    """One cited event revision. IDs denote canonical commitments, parents and origins."""

    event_id: str
    issuer_id: str
    commitment_id: str
    origin_id: str
    mechanism: str
    published_at: datetime
    known_at: datetime
    revision: int = 1
    parent_id: str | None = None
    primary: bool = True
    permitted: bool = True
    active: bool = True
    independent: bool = True
    cited: bool = True
    imported: bool = False
    contradicts: bool = False

    def __post_init__(self) -> None:
        if self.published_at.utcoffset() is None or self.known_at.utcoffset() is None:
            raise ValueError("Support requires timezone-aware dates")
        if not self.event_id.strip() or self.revision < 1:
            raise ValueError("Missing event revision")
        flags = (
            self.primary,
            self.permitted,
            self.active,
            self.independent,
            self.cited,
            self.imported,
            self.contradicts,
        )
        if any(type(value) is not bool for value in flags):
            raise ValueError("Missing or malformed evidence flags")

    @property
    def identities(self) -> tuple[str, ...]:
        return (
            self.issuer_id,
            self.issuer_id if self.parent_id is None else self.parent_id,
            self.commitment_id,
            self.origin_id,
        )


@dataclass(frozen=True)
class Eligibility:
    eligible: bool
    reason: str
    event_ids: tuple[str, ...]
    digest: str
    mechanism: str


def check_support(mechanism: str, events: list[Support], cutoff: datetime) -> Eligibility:
    """Find three disjoint witnesses, without greedily consuming a shared project.

    Call with all related current evidence, including opposition, not just
    the model's suggested references. New revisions replace older ones before
    filtering by permission or validity so a withdrawal cannot resurrect a fact.
    """
    if cutoff.utcoffset() is None or not mechanism.strip():
        raise ValueError("A mechanism and timezone-aware cutoff are required")
    window = cutoff.astimezone(UTC) - timedelta(days=30)
    latest: dict[str, Support] = {}
    for row in events:
        if row.known_at > cutoff:
            continue
        old = latest.get(row.event_id)
        if not old or row.revision > old.revision:
            latest[row.event_id] = row
        elif row.revision == old.revision and old != row:
            raise ValueError("Conflicting event revision")
    qualified = []
    for key in sorted(latest):
        item = latest[key]
        if item.mechanism != mechanism or not item.active or item.published_at > cutoff:
            continue
        if item.contradicts:
            return Eligibility(False, "material_contradiction", (), "", mechanism)
        if (
            item.primary
            and item.permitted
            and item.cited
            and item.independent
            and not item.imported
            and item.published_at >= window
            and all(value.strip() for value in item.identities)
        ):
            qualified.append(item)
    # Bound the cubic search to a single model packet. A larger packet must be
    # split by the scheduler, never silently truncated to obtain an approval.
    if len(qualified) > 100:
        return Eligibility(False, "oversized_packet", (), "", mechanism)
    for trio in combinations(qualified, 3):
        if all(len({row.identities[i] for row in trio}) == 3 for i in range(4)):
            digest = input_digest(
                {
                    "mechanism": mechanism,
                    "evidence": [(e.event_id, e.revision, e.identities) for e in qualified],
                }
            )
            # Keep every disjoint witness so a later withdrawal can suspend the whole case.
            witnesses = trio
            if len(qualified) <= 20 and all(
                len({row.identities[i] for row in qualified}) == len(qualified) for i in range(4)
            ):
                witnesses = tuple(qualified)
            return Eligibility(
                True, "eligible", tuple(e.event_id for e in witnesses), digest, mechanism
            )
    return Eligibility(False, "insufficient_independence", (), "", mechanism)


@dataclass(frozen=True)
class Proposal:
    """Only allow references to the authorized model packet. Never execute generated text."""

    mechanism: str
    supporting: tuple[str, ...]
    opposing: tuple[str, ...] = ()

    def check(self, events: list[Support], cutoff: datetime) -> Eligibility:
        refs = self.supporting + self.opposing
        packet = {e.event_id: e for e in events if e.mechanism == self.mechanism}
        if (
            not self.supporting
            or len(set(refs)) != len(refs)
            or len(packet) != len(events)
            or set(packet) != set(refs)
            or any(
                not e.cited
                or not e.permitted
                or not e.active
                or e.imported
                or e.known_at > cutoff
                or e.published_at > cutoff
                or e.contradicts != (e.event_id in self.opposing)
                for e in events
            )
        ):
            return Eligibility(False, "invalid_references", (), "", self.mechanism)
        return check_support(self.mechanism, events, cutoff)


@dataclass(frozen=True)
class Vote:
    verdict: str
    probability: float
    confidence: float
    shared: float
    contradiction: float
    model: str = OPENAI_DECISION_MODEL
    usage_valid: bool = True


def valid_vote(vote: Vote | None) -> bool:
    """Validate a recorded, typed response before persisting any probabilities."""
    if (
        not isinstance(vote, Vote)
        or vote.verdict not in ("approve", "hold", "reject")
        or vote.model != OPENAI_DECISION_MODEL
        or vote.usage_valid is not True
    ):
        return False
    scores = (vote.probability, vote.confidence, vote.shared, vote.contradiction)
    return all(type(p) in (int, float) and 0 <= p <= 1 and isfinite(p) for p in scores)


def passes_vote(vote: Vote | None) -> bool:
    """Development fixture policy. Live calibration and authorization are separate."""
    return (
        vote is not None
        and valid_vote(vote)
        and vote.verdict == "approve"
        and vote.probability >= 0.95
        and vote.confidence >= 0.90
        and vote.shared >= 0.90
        and vote.contradiction <= 0.05
    )


@dataclass(frozen=True)
class Theme:
    mechanism: str
    revision: int = 0
    status: Literal["candidate", "approved", "suspended"] = "candidate"
    evidence_digest: str = ""
    support: tuple[str, ...] = ()
    lock_reason: str = ""

    def suspend(self, reason: str) -> "Theme":
        if not reason.strip():
            raise ValueError("Suspension reason is required")
        return replace(self, status="suspended", lock_reason=reason, revision=self.revision + 1)


@dataclass(frozen=True)
class Transition:
    theme: Theme
    reason: str
    notice: bool = False


def decide(
    theme: Theme,
    support: Eligibility,
    *,
    vote: Vote | None,
    expected_revision: int,
    expected_digest: str,
    paused: bool = False,
    restore: bool = False,
    opted_in: bool = False,
) -> Transition:
    """Evaluate a previously requested vote against the *current* locked record.

    Withdrawals and owner vetoes call Theme.suspend independently of this path.
    Restore requires an owner confirmation bound to this revision, input digest
    and a new decision. The calling writer owns token consumption and idempotency.
    """
    if theme.mechanism != support.mechanism or expected_revision != theme.revision:
        return Transition(theme, "stale_candidate")
    if paused:
        return Transition(theme, "paused")
    if (theme.status == "suspended") != restore:
        return Transition(theme, "suspension_lock")
    if (
        not support.eligible
        or not support.digest
        or not 3 <= len(support.event_ids) <= 20
        or len(set(support.event_ids)) != len(support.event_ids)
    ):
        return Transition(theme, support.reason)
    if support.digest != expected_digest:
        return Transition(theme, "changed_evidence")
    if not restore and theme.evidence_digest == support.digest:
        return Transition(theme, "unchanged")
    if not passes_vote(vote):
        return Transition(theme, "vote_held")
    published = Theme(
        theme.mechanism, theme.revision + 1, "approved", support.digest, support.event_ids
    )
    return Transition(
        published, "restored" if restore else "approved", opted_in and theme.status == "candidate"
    )
