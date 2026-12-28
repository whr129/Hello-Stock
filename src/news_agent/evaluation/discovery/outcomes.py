"""Private, offline outcome study. Inputs are first approvals and adjudicated disclosures.

Use only dated, rights-checked input panels. No outcome enters a discovery candidate or rank.
"""

from collections import Counter, defaultdict
from datetime import datetime
from random import Random
from statistics import mean, median
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from news_agent.v2.replay import timestamp

from . import Record
from .market import Signal, measure, summarize


class FrozenApproval(Record):
    """Freeze before opening the price panel, even if the mechanism is later suspended."""

    model_config = ConfigDict(frozen=True)
    mechanism: str = Field(min_length=1)
    approved_at: str
    policy: str = Field(min_length=1)
    cohort: Literal["synthetic", "historical", "prospective"]
    direction: Literal["up", "down", "mixed"]
    members: tuple[str, ...]
    sector: str = Field(min_length=1)
    benchmark: str = Field(min_length=1)
    benchmark_version: str = Field(min_length=1)
    milestone: str = Field(min_length=1)
    invalidator: str = Field(min_length=1)
    evidence_refs: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_approval(self):
        timestamp(self.approved_at)
        if not all(self.evidence_refs) or len(self.members) != len(set(self.members)):
            raise ValueError("Supply a cited approval with distinct original issuers")
        return self

    def signal(self) -> Signal:
        return Signal(
            id=self.mechanism,
            signal_at=self.approved_at,
            direction=self.direction,
            members=list(self.members),
            sector=self.sector,
        )


class Disclosure(Record):
    """A reviewed business milestone, never inferred from the return or a missing price."""

    mechanism: str = Field(min_length=1)
    published_at: str
    observed_at: str
    ref: str = Field(min_length=1)
    verdict: Literal["confirmed", "contradicted", "unresolved"]
    permitted: bool

    @model_validator(mode="after")
    def validate_order(self):
        if timestamp(self.published_at) > timestamp(self.observed_at):
            raise ValueError("Disclosure could not have been known before publication")
        return self


def evaluate(
    approvals: list[FrozenApproval],
    disclosures: list[Disclosure],
    market: dict,
    as_of: datetime,
    *,
    expected_sessions: list[str] | None = None,
    first_briefs: dict[str, str] | None = None,
) -> list[dict]:
    """Measure one versioned cohort. A restored signal is never a second first approval.

    The optional independent calendar detects missing sessions that a price panel alone
    cannot discover. The last reviewed business state at each actual exit is independent
    of price availability. Withhold unresolved conflicts and references lacking rights.
    """
    if as_of.tzinfo is None:
        raise ValueError("Supply an explicit timezone")
    if expected_sessions is not None and expected_sessions != [
        session["session"] for session in market["sessions"]
    ]:
        raise ValueError("Calendar differs from the frozen session inventory")
    versions = {(a.cohort, a.benchmark_version, a.policy) for a in approvals}
    if len(versions) > 1 or any(a.benchmark != market["benchmark_issuer_id"] for a in approvals):
        raise ValueError("Separate benchmark, policy and cohort versions")
    by_id = {a.mechanism: a for a in approvals}
    evidence = defaultdict(list)
    for item in disclosures:
        if item.mechanism not in by_id:
            raise ValueError("Disclosure outside inventory")
        if timestamp(item.published_at) <= timestamp(by_id[item.mechanism].approved_at):
            raise ValueError("Business review requires a later disclosure")
        evidence[item.mechanism].append(item)
    rows = measure([a.signal() for a in approvals], market, as_of)
    for row in rows:
        approval = by_id[row["id"]]
        row.update(
            as_of=as_of.isoformat(),
            cohort=approval.cohort,
            policy=approval.policy,
            benchmark_version=approval.benchmark_version,
            issuers=approval.members,
            approval_refs=approval.evidence_refs,
            business="pending",
            business_refs=[],
        )
        brief = (first_briefs or {}).get(approval.mechanism)
        if brief is not None and timestamp(brief) <= as_of:
            if timestamp(brief) < timestamp(approval.approved_at):
                raise ValueError("A first brief cannot precede approval")
            row["first_brief_at"] = brief
        if "closed_at" not in row:
            continue
        closed = timestamp(row["closed_at"])
        row["business"] = "unresolved"
        known = [d for d in evidence[approval.mechanism] if timestamp(d.observed_at) <= closed]
        if known:
            # Observation controls availability. Backfilling an older release cannot
            # supersede a newer published disclosure already known by this horizon.
            latest = max(timestamp(d.published_at) for d in known)
            current = [d for d in known if timestamp(d.published_at) == latest]
            if all(d.permitted for d in current):
                verdicts = {d.verdict for d in current}
                if len(verdicts) == 1:
                    row["business"] = verdicts.pop()
                row["business_refs"] = sorted({d.ref for d in current})
    return rows


def _blocks(rows: list[dict]) -> list[list[dict]]:
    """Resample connected components of overlapping windows or shared issuers."""
    blocks: list[list[dict]] = []
    for row in rows:
        joined = [row]
        keep = []
        for block in blocks:
            if any(
                (item["entry"] <= row["exit"] and row["entry"] <= item["exit"])
                or set(item["issuers"]).intersection(row["issuers"])
                for item in block
            ):
                joined.extend(block)
            else:
                keep.append(block)
        blocks = [*keep, joined]
    return blocks


def _relative(blocks: list[list[dict]], field: str) -> dict:
    values = [r[field] for block in blocks for r in block]
    bounds = None
    if len(blocks) >= 10:
        rng = Random(42)
        # Draw whole dependent groups, retaining the original one-mechanism-one-vote mean.
        totals = [(sum(r[field] for r in block), len(block)) for block in blocks]
        draws = []
        for _ in range(1000):
            sample = rng.choices(totals, k=len(totals))
            draws.append(sum(v for v, _ in sample) / sum(n for _, n in sample))
        draws.sort()
        bounds = [draws[24], draws[974]]
    return {
        "mean": mean(values) if values else None,
        "median": median(values) if values else None,
        "mean_ci95": bounds,
    }


def scorecard(rows: list[dict]) -> list[dict]:
    """Preserve misses, sparse samples and diagnostics separately by horizon."""
    if (
        len(
            {
                (r["cohort"], r["benchmark"], r["benchmark_version"], r["policy"], r["as_of"])
                for r in rows
            }
        )
        > 1
    ):
        raise ValueError("Incompatible cohorts")
    if len({(r["id"], r["days"]) for r in rows}) != len(rows):
        raise ValueError("Duplicate outcome window")
    result = summarize(rows)
    for metric in result:
        window = [r for r in rows if r["days"] == metric["days"]]
        blocks = _blocks([r for r in window if r["status"] == "measured"])
        business = Counter(r["business"] for r in window)
        metric.update(
            approvals=len(window),
            business={
                k: business[k] for k in ("confirmed", "contradicted", "unresolved", "pending")
            },
            blocks=len(blocks),
            relative_sector=_relative(blocks, "signed_sector_excess"),
            relative_market=_relative(blocks, "signed_benchmark_excess"),
        )
    return result
