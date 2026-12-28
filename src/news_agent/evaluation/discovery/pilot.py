"""Score a private, predeclared discovery trial offline. Print aggregate JSON only."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, Field, model_validator

from news_agent.v2.replay import MAX_FILE_BYTES

from . import Record

NY = ZoneInfo("America/New_York")
DAYS = 20
Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]+$", max_length=128)]
USD = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=8)]


class Manifest(Record, frozen=True):
    dataset: Literal["synthetic", "prospective"]
    frozen_at: AwareDatetime
    calendar_id: Id
    dates: tuple[date, ...] = Field(min_length=DAYS, max_length=DAYS)
    protocol_id: Id
    roster_id: Id
    sources_id: Id
    versions_id: Id
    remaining_evaluation_usd: USD = Field(le=10)

    @model_validator(mode="after")
    def predeclared(self) -> Self:
        if (
            tuple(sorted(set(self.dates))) != self.dates
            or any(day.weekday() >= 5 for day in self.dates)
            or self.frozen_at.astimezone(NY).date() >= self.dates[0]
        ):
            raise ValueError("Expected a predeclared, ordered exchange calendar")
        return self

    @property
    def cutoffs(self) -> tuple[datetime, ...]:
        return tuple(datetime.combine(day, time(18), NY) for day in self.dates)


class Slot(Record):
    """One displayed appearance with its blinded, normalized development key."""

    card_id: Id
    development_id: Id
    rating: Literal["useful", "already_knew", "irrelevant"] | None
    material_claims: int = Field(ge=0)
    supported_claims: int | None = Field(ge=0)

    @model_validator(mode="after")
    def claims(self) -> Self:
        if self.supported_claims is not None and self.supported_claims > self.material_claims:
            raise ValueError("Supported claims exceed material claims")
        return self


class Day(Record):
    cutoff: AwareDatetime
    reversals: tuple[Id, ...]

    @model_validator(mode="after")
    def unique_reversals(self) -> Self:
        if len(set(self.reversals)) != len(self.reversals):
            raise ValueError("Duplicate reversal")
        return self


class Session(Day):
    status: Literal["complete", "quiet", "failed", "incomplete"]
    slots: tuple[Slot, ...] = Field(max_length=2)
    provider_usd: USD | None
    other_usd: USD | None
    review_minutes: int | None = Field(ge=0)

    @model_validator(mode="after")
    def quiet(self) -> Self:
        if self.status == "quiet" and self.slots:
            raise ValueError("A quiet session cannot contain research slots")
        return self


class Audit(Day):
    complete: bool
    coverage_gaps: int = Field(ge=0)
    critical_failures: int = Field(ge=0)
    eligible: tuple[Id, ...]

    @model_validator(mode="after")
    def unique_eligible(self) -> Self:
        if len(set(self.eligible)) != len(self.eligible):
            raise ValueError("Duplicate census entry")
        return self


class Recording[T: Day](Record):
    manifest_sha256: str
    rows: tuple[T, ...] = Field(max_length=DAYS)


def _costs(manifest: Manifest, sessions: dict[datetime, Session], useful: int) -> dict:
    missing = DAYS - len(sessions)
    fees = sum((s.provider_usd for s in sessions.values() if s.provider_usd is not None), Decimal())
    other = sum((s.other_usd for s in sessions.values() if s.other_usd is not None), Decimal())
    unknown_fees = missing > 0 or any(s.provider_usd is None for s in sessions.values())
    unknown_costs = missing + sum(
        s.provider_usd is None or s.other_usd is None for s in sessions.values()
    )
    unknown_effort = missing + sum(s.review_minutes is None for s in sessions.values())
    total = None if unknown_costs else float(fees + other)
    over_budget = fees > manifest.remaining_evaluation_usd
    return {
        "known_provider_usd": float(fees),
        "known_other_usd": float(other),
        "over_budget": None if unknown_fees and not over_budget else over_budget,
        "unknown_cost_sessions": unknown_costs,
        "unknown_effort_sessions": unknown_effort,
        "known_review_minutes": sum(s.review_minutes or 0 for s in sessions.values()),
        "total_usd": total,
        "cost_per_useful_usd": total / useful if total is not None and useful else None,
    }


def _score(
    manifest: Manifest, sessions: dict[datetime, Session], audits: dict[datetime, Audit]
) -> dict:
    counts = Counter(s.status for s in sessions.values())
    census = {key for a in audits.values() for key in a.eligible}
    qualified = {
        cutoff: a.eligible for cutoff, a in audits.items() if a.complete and not a.coverage_gaps
    }
    surfaced: set[str] = set()
    seen: set[str] = set()
    cards: dict[str, str] = {}
    for cutoff in manifest.cutoffs:
        session, audit = sessions.get(cutoff), audits.get(cutoff)
        if audit is not None:
            counts["required_reversals"] += len(audit.reversals)
            if session is None:
                counts["unknown_reversals"] += len(audit.reversals)
            else:
                counts["missed_reversals"] += len(set(audit.reversals) - set(session.reversals))
                counts["unexpected_reversals"] += len(set(session.reversals) - set(audit.reversals))
        if session is None:
            continue
        eligible = qualified.get(cutoff)
        if session.status in ("quiet", "complete") and not session.slots:
            counts["abstentions"] += 1
            if session.status == "quiet" and eligible == ():
                counts["verified_quiet"] += 1
        for slot in session.slots:
            key = slot.development_id
            if cards.setdefault(slot.card_id, key) != key:
                raise ValueError("Conflicting development keys for one card")
            counts["slots"] += 1
            counts["unrated_slots"] += slot.rating is None
            counts["material"] += slot.material_claims
            if slot.supported_claims is None:
                counts["unreviewed"] += slot.material_claims
            else:
                counts["supported"] += slot.supported_claims
            verified = (
                eligible is not None
                and key in eligible
                and slot.material_claims > 0
                and slot.supported_claims == slot.material_claims
            )
            if verified:
                surfaced.add(key)
            # Never move first exposure to a better rated or better supported repeat.
            if key in seen:
                counts["repeats"] += 1
                continue
            seen.add(key)
            counts[slot.rating or "unrated"] += 1
            if verified and slot.rating == "useful":
                counts["credited"] += 1

    slots, useful, material = counts["slots"], counts["credited"], counts["material"]
    return {
        "expected_sessions": DAYS,
        "missing_sessions": DAYS - len(sessions),
        "failed_sessions": counts["failed"],
        "incomplete_sessions": counts["incomplete"],
        "complete_sessions": counts["complete"] + counts["quiet"],
        "declared_quiet_sessions": counts["quiet"],
        "verified_quiet_sessions": counts["verified_quiet"],
        "abstentions": counts["abstentions"],
        "missing_audits": DAYS - len(audits),
        "incomplete_audits": sum(not a.complete for a in audits.values()),
        "coverage_gaps": sum(a.coverage_gaps for a in audits.values()),
        "eligible_developments": len(census),
        "verified_surfaced": len(surfaced),
        "eligible_not_verified": len(census - surfaced),
        "displayed_slots": slots,
        "first_appearances": len(seen),
        "already_knew": counts["already_knew"],
        "irrelevant": counts["irrelevant"],
        "unrated_slots": counts["unrated_slots"],
        "unrated_first_appearances": counts["unrated"],
        "useful_ratings": counts["useful"],
        "useful_discoveries": useful,
        "useful_share": useful / slots if slots and any(qualified.values()) else None,
        "repeats": counts["repeats"],
        "repeat_share": counts["repeats"] / slots if slots else None,
        "material_claims": material,
        "supported_claims": counts["supported"],
        "unreviewed_claims": counts["unreviewed"],
        "evidence_support": counts["supported"] / material
        if material and not counts["unreviewed"]
        else None,
        "required_reversals": counts["required_reversals"],
        "missed_reversals": counts["missed_reversals"],
        "unknown_reversals": counts["unknown_reversals"],
        "unexpected_reversals": counts["unexpected_reversals"],
        "critical_failures": sum(a.critical_failures for a in audits.values()),
        **_costs(manifest, sessions, useful),
    }


def _screen(metrics: dict, dataset: str) -> str:
    if (
        dataset == "synthetic"
        or metrics["useful_share"] is None
        or not metrics["material_claims"]
        or any(
            metrics[key]
            for key in (
                "missing_sessions",
                "failed_sessions",
                "incomplete_sessions",
                "missing_audits",
                "incomplete_audits",
                "coverage_gaps",
                "unrated_first_appearances",
                "unreviewed_claims",
                "critical_failures",
                "missed_reversals",
                "unexpected_reversals",
                "unknown_cost_sessions",
                "unknown_effort_sessions",
            )
        )
    ):
        return "inconclusive"
    if (
        metrics["over_budget"]
        or metrics["useful_share"] < 0.60
        or metrics["repeat_share"] >= 0.10
        or metrics["evidence_support"] < 0.95
    ):
        return "revise_or_stop"
    return "independent_review_required"


def evaluate(folder: Path, manifest_sha256: str) -> dict:
    """Join only on scheduled instants. Neither observations nor audits define the sample."""

    def read(name: str) -> bytes:
        path = folder / name
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("Oversized pilot file")
        return path.read_bytes()

    raw = read("manifest.json")
    if hashlib.sha256(raw).hexdigest() != manifest_sha256:
        raise ValueError("Frozen manifest mismatch")
    manifest = Manifest.model_validate_json(raw)
    now = datetime.now(UTC)

    def indexed[T: Day](name: str, row_type: type[T]) -> dict[datetime, T]:
        recording = Recording[row_type].model_validate_json(read(name))
        if recording.manifest_sha256 != manifest_sha256:
            raise ValueError("Mixed trial manifests")
        rows = {}
        for row in recording.rows:
            if row.cutoff in rows or row.cutoff not in manifest.cutoffs:
                raise ValueError("Duplicate or off-calendar cutoff")
            if manifest.dataset == "prospective" and row.cutoff > now:
                raise ValueError("Future session")
            rows[row.cutoff] = row
        return rows

    metrics = _score(manifest, indexed("sessions.json", Session), indexed("audit.json", Audit))
    return {
        "dataset": manifest.dataset,
        "screen": _screen(metrics, manifest.dataset),
        "metrics": metrics,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--manifest-sha256", required=True, help="Independently retained digest")
    args = parser.parse_args()
    try:
        report = evaluate(args.folder, args.manifest_sha256)
    except (ValueError, OSError, OverflowError):
        # Private values can occur in paths, field names, validation messages and record IDs.
        parser.error("Cannot score pilot. Check the frozen manifest, files and session cutoffs.")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
