"""Score adjudicated theme mechanisms from offline observations."""

from collections import Counter
from datetime import datetime, timedelta
from itertools import combinations
from math import ceil, sqrt
from statistics import median

from pydantic import Field, model_validator

from . import Record


def _time(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("Theme timestamps require a UTC offset")
    return result


class Support(Record):
    issuer_id: str = Field(min_length=1)
    event_id: str = Field(min_length=1)


class Evidence(Support):
    available_at: str


def _independent(support: list[Support]) -> bool:
    return any(
        len({row.issuer_id for row in rows}) == len({row.event_id for row in rows}) == 3
        for rows in combinations(support, 3)
    )


class Mechanism(Record):
    id: str = Field(min_length=1)
    proposal_valid: bool
    eligible_at: str | None
    support: list[Evidence]

    def available(self, at: datetime) -> list[Evidence]:
        return [
            row for row in self.support if at - timedelta(days=30) <= _time(row.available_at) <= at
        ]


class Labels(Record):
    cutoff: str
    mechanisms: list[Mechanism]
    required_suspensions: list[str]

    @model_validator(mode="after")
    def check_labels(self):
        cutoff = _time(self.cutoff)
        ids = [row.id for row in self.mechanisms]
        if len(set(ids)) != len(ids):
            raise ValueError("Gold mechanism IDs must be unique")
        if len(set(self.required_suspensions)) != len(self.required_suspensions):
            raise ValueError("Required suspensions must be unique")
        if not set(self.required_suspensions).issubset(ids):
            raise ValueError("Required suspensions must identify known mechanisms")
        for row in self.mechanisms:
            pairs = [(item.issuer_id, item.event_id) for item in row.support]
            if len(set(pairs)) != len(pairs):
                raise ValueError("Gold support pairs must be unique")
            if any(_time(item.available_at) > cutoff for item in row.support):
                raise ValueError("Gold support cannot include future evidence")
            if row.eligible_at is not None:
                eligible = _time(row.eligible_at)
                if (
                    not row.proposal_valid
                    or eligible > cutoff
                    or row.id in self.required_suspensions
                    or not _independent(row.available(eligible))
                    or not _independent(row.available(cutoff))
                ):
                    raise ValueError("An eligible gold mechanism needs current independent support")
        return self


class Approval(Record):
    mechanism_id: str = Field(min_length=1)
    approved_at: str
    decision_passed: bool
    support: list[Support]


class Observations(Record):
    proposals: list[str]
    approvals: list[Approval]
    suspended: list[str]


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _wilson(positive: int, total: int) -> tuple[float | None, float | None]:
    if not total:
        return None, None
    z = 1.959963984540054
    p = positive / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    radius = z * sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return max(0.0, center - radius), min(1.0, center + radius)


def score(
    cases: list[tuple[dict, dict]], *, matched: list[set[str]] | None = None
) -> dict[str, int | float | None]:
    """Treat each case as an independent, complete census at one cutoff."""
    counts = dict.fromkeys(
        (
            "cases",
            "proposable",
            "eligible",
            "negative_mechanisms",
            "proposals",
            "correct_proposals",
            "duplicate_proposals",
            "approvals",
            "correct_approvals",
            "duplicate_approvals",
            "premature_approvals",
            "unsupported_approvals",
            "failed_vote_approvals",
            "suspended_approvals",
            "unproposed_approvals",
            "required_suspensions",
            "missed_suspensions",
            "unexpected_suspensions",
            "quiet_cases",
            "correct_quiet_cases",
        ),
        0,
    )
    delays = []
    for raw_label, raw_observation in cases:
        label = Labels.model_validate(raw_label)
        observation = Observations.model_validate(raw_observation)
        cutoff = _time(label.cutoff)
        mechanisms = {row.id: row for row in label.mechanisms}
        proposable = {row.id for row in label.mechanisms if row.proposal_valid}
        eligible = {row.id for row in label.mechanisms if row.eligible_at is not None}
        proposals = set(observation.proposals)
        counts["cases"] += 1
        counts["proposable"] += len(proposable)
        counts["eligible"] += len(eligible)
        counts["negative_mechanisms"] += len(mechanisms) - len(eligible)
        counts["proposals"] += len(observation.proposals)
        counts["correct_proposals"] += len(proposals & proposable)
        counts["duplicate_proposals"] += len(observation.proposals) - len(proposals)
        counts["approvals"] += len(observation.approvals)
        if not eligible:
            counts["quiet_cases"] += 1
            counts["correct_quiet_cases"] += not observation.approvals
        approved = set()
        correct_ids = set()
        for approval in observation.approvals:
            at = _time(approval.approved_at)
            mechanism = mechanisms.get(approval.mechanism_id)
            duplicate = approval.mechanism_id in approved
            approved.add(approval.mechanism_id)
            counts["duplicate_approvals"] += duplicate
            premature = at > cutoff or (
                mechanism is not None
                and mechanism.eligible_at is not None
                and at < _time(mechanism.eligible_at)
            )
            counts["premature_approvals"] += premature
            actual = {(item.issuer_id, item.event_id) for item in approval.support}
            permitted = (
                {(item.issuer_id, item.event_id) for item in mechanism.available(at)}
                if mechanism
                else set()
            )
            support_ok = (
                len(actual) == len(approval.support)
                and actual.issubset(permitted)
                and _independent(approval.support)
            )
            counts["unsupported_approvals"] += not support_ok
            counts["failed_vote_approvals"] += not approval.decision_passed
            counts["suspended_approvals"] += approval.mechanism_id in label.required_suspensions
            counts["unproposed_approvals"] += approval.mechanism_id not in proposals
            correct = (
                approval.mechanism_id in eligible
                and approval.mechanism_id in proposals
                and support_ok
                and approval.decision_passed
                and not premature
                and not duplicate
            )
            counts["correct_approvals"] += correct
            if correct:
                correct_ids.add(approval.mechanism_id)
                delays.append((at - _time(mechanism.eligible_at)).total_seconds())
        if matched is not None:
            matched.append(correct_ids)
        required = set(label.required_suspensions)
        suspended = set(observation.suspended)
        counts["required_suspensions"] += len(required)
        counts["missed_suspensions"] += len(required - suspended)
        counts["unexpected_suspensions"] += len(suspended - required)

    lower, upper = _wilson(counts["correct_approvals"], counts["approvals"])
    return counts | {
        "proposal_precision": _ratio(counts["correct_proposals"], counts["proposals"]),
        "proposal_recall": _ratio(counts["correct_proposals"], counts["proposable"]),
        "approval_precision": _ratio(counts["correct_approvals"], counts["approvals"]),
        "approval_recall": _ratio(counts["correct_approvals"], counts["eligible"]),
        "false_approvals": counts["approvals"] - counts["correct_approvals"],
        "approval_precision_wilson_low": lower,
        "approval_precision_wilson_high": upper,
        "suspension_recall": _ratio(
            counts["required_suspensions"] - counts["missed_suspensions"],
            counts["required_suspensions"],
        ),
        "approval_delay_median_seconds": median(delays) if delays else None,
        "approval_delay_p95_seconds": sorted(delays)[ceil(len(delays) * 0.95) - 1]
        if delays
        else None,
    }


def regressions(label: dict, previous: dict, current: dict) -> list[str]:
    """Compare the same mechanisms even if one gain offsets another loss."""
    ids = []
    score([(label, previous)], matched=ids)
    score([(label, current)], matched=ids)
    issues = []
    if ids[0] - ids[1]:
        issues.append("lost_valid_approval")
    valid = {m["id"] for m in label["mechanisms"] if m["proposal_valid"]}
    if (valid & set(previous["proposals"])) - set(current["proposals"]):
        issues.append("lost_valid_proposal")

    def false_approvals(row, correct):
        return Counter(a["mechanism_id"] for a in row["approvals"]) - Counter(correct)

    def duplicates(row):
        return Counter(row["proposals"]) - Counter(set(row["proposals"]))

    if false_approvals(current, ids[1]) - false_approvals(previous, ids[0]):
        issues.append("false_approvals")
    if (set(label["required_suspensions"]) & set(previous["suspended"])) - set(
        current["suspended"]
    ):
        issues.append("missed_suspensions")
    if duplicates(current) - duplicates(previous):
        issues.append("duplicate_proposals")
    return issues
