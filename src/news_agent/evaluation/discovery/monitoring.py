"""Offline, host-only quality sections. Run with --synthetic for reproducible previews.

This module cannot read credentials, schedule or send. The host owns period keys and
receipts. Keep the outcome rows private, out of both MCP and the model context.
"""

import argparse
import json
from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import Field, model_validator

from news_agent.evaluation.event_study import NY
from news_agent.v2.replay import timestamp

from . import Record
from .outcomes import Disclosure, FrozenApproval, evaluate, scorecard


class WeekAudit(Record):
    """Counts from a closed New York week. Unknown assessments remain pending."""

    monday: date
    expected: int = Field(ge=0)
    failed: int = Field(ge=0)
    approved: int = Field(ge=0)
    withdrawn: int = Field(ge=0)
    unrated: int = Field(ge=0)
    eligible: int | None = Field(default=None, ge=0)
    missed: int | None = Field(default=None, ge=0)
    repeats: int | None = Field(default=None, ge=0)
    fallbacks: int | None = Field(default=None, ge=0)
    gaps: int = Field(default=0, ge=0)
    median_lag_seconds: float | None = Field(default=None, ge=0)
    main_miss: Literal["capture", "extraction", "grouping", "vote", "ranking"] | None = None

    @model_validator(mode="after")
    def coherent_counts(self):
        if self.monday.weekday() != 0 or self.failed > self.expected:
            raise ValueError("Invalid weekly schedule")
        if self.missed is not None and (
            self.eligible is None
            or self.missed > self.eligible
            or self.eligible - self.missed > self.approved
        ):
            raise ValueError("Inconsistent independent review")
        if self.main_miss and not self.missed:
            raise ValueError("A reason requires a reviewed miss")
        return self

    @property
    def complete(self) -> bool:
        return bool(self.expected and not self.failed and not self.gaps and self.missed is not None)


def weekly_text(current: WeekAudit, previous: WeekAudit | None = None) -> str:
    """Generate a bounded aggregate only. A quiet week cannot trigger a routine send."""
    if not any(
        (
            current.approved,
            current.withdrawn,
            current.eligible,
            current.failed,
            current.gaps,
            current.unrated,
            current.repeats,
            current.fallbacks,
        )
    ):
        return ""
    eligible = current.eligible if current.eligible is not None else "pending"
    missed = current.missed if current.missed is not None else "pending"
    end = current.monday + timedelta(days=6)
    parts = [
        f"Review · {current.monday} to {end} NY",
        f"Expected {current.expected} · failed {current.failed} · coverage gaps {current.gaps}",
        f"Eligible {eligible} · approved {current.approved} · missed {missed}",
        f"Withdrawn {current.withdrawn} · unrated {current.unrated}",
    ]
    if current.main_miss:
        parts.append(f"Main miss at {current.main_miss}")
    if current.median_lag_seconds is not None:
        parts.append(f"Median detection lag {current.median_lag_seconds / 60:.1f} min")
    if current.repeats is not None:
        parts.append(f"Repeats {current.repeats}")
    if current.fallbacks is not None:
        parts.append(f"Fallbacks {current.fallbacks}")
    if (
        current.complete
        and previous
        and previous.complete
        and previous.monday + timedelta(days=7) == current.monday
    ):
        parts.append(f"Approvals vs prior week {current.approved - previous.approved:+d}")
    else:
        parts.append("Prior comparison unavailable")
    return "\n".join(parts)


def monthly_text(rows: list[dict], month: str, *, amendment: bool = False) -> str:
    """Report actual exits for one closed month. A correction is explicitly labelled."""
    if str(date.fromisoformat(f"{month}-01"))[:7] != month:
        raise ValueError("Expected YYYY-MM")
    if any(month >= str(timestamp(r["as_of"]).astimezone(NY).date())[:7] for r in rows):
        raise ValueError("Cannot summarize an open or future month")
    due = [r for r in rows if r.get("exit", "")[:7] == month]
    # Never assign a return to a target month if the calendar has no actual close.
    unknown = sum(r["status"] == "calendar_gap" and r["target"][:7] == month for r in rows)
    if not due and not unknown:
        return ""
    label = "Outcome amendment" if amendment else "Outcomes"
    parts = [f"{label} · {month} · direction-adjusted hits"]
    if unknown:
        parts.append(f"Missing exit calendar for {unknown} targets")
    for m in scorecard(due):
        if not m["approvals"]:
            continue
        n = m["measured"]
        counts = m["business"]
        parts.append(
            f"{m['days']}d · measured {n}/{m['approvals']} · gaps {m['gaps']} · "
            f"unscored {m['unscored']}"
        )
        if n:
            parts.append(
                f"Direction {m['direction_hits']}/{n} · vs sector {m['sector_hits']}/{n} · "
                f"vs market {m['benchmark_hits']}/{n} · "
                f"sector vs market {m['sector_trend_hits']}/{n}"
            )
        parts.append(
            f"Business confirmed {counts['confirmed']} · contradicted {counts['contradicted']} · "
            f"unresolved {counts['unresolved']}"
        )
    return "\n".join(parts)


def synthetic_rows() -> list[dict]:
    """Overlapping invented baskets and weekday sessions. No claims about real securities."""
    approvals = [
        FrozenApproval(
            mechanism=key,
            approved_at=when + "T16:00:00Z",
            policy="fixture-v1",
            cohort="synthetic",
            direction=direction,
            members=members,
            sector="SECTOR",
            benchmark="MARKET",
            benchmark_version="fixture-v1",
            milestone="production order",
            invalidator="withdrawal",
            evidence_refs=(f"{key}-1",),
        )
        for key, when, direction, members in (
            ("positive", "2025-07-03", "up", ("A", "B")),
            ("negative", "2025-10-01", "down", ("B",)),
            ("flat", "2025-11-29", "up", ("A", "C")),
            ("delisted", "2025-11-29", "up", ("A", "X")),
            ("mixed", "2025-11-29", "mixed", ("A",)),
            ("recent", "2025-12-31", "up", ("A",)),
        )
    ]
    reviews = [
        Disclosure(
            mechanism=key,
            published_at=when + "T15:00:00Z",
            observed_at=when + "T16:00:00Z",
            verdict=verdict,
            ref=f"review-{key}-{when}",
            permitted=True,
        )
        for key, when, verdict in (
            ("positive", "2025-07-23", "confirmed"),
            ("positive", "2025-12-02", "contradicted"),
            ("negative", "2025-12-02", "confirmed"),
        )
    ]
    market = {"benchmark_issuer_id": "MARKET", "prices": [], "sessions": []}
    day = date(2025, 7, 1)
    while day <= date(2026, 1, 5):
        if day.weekday() < 5:
            market["sessions"].append(
                {
                    "session": str(day),
                    "open_at": datetime.combine(day, time(9, 30), NY).isoformat(),
                    "close_at": datetime.combine(day, time(16), NY).isoformat(),
                }
            )
            for ticker, close in {
                "A": 120,
                "B": 90,
                "C": 80,
                "X": 10,
                "SECTOR": 104,
                "MARKET": 102,
            }.items():
                if ticker == "X" and day >= date(2025, 12, 15):
                    continue
                market["prices"].append(
                    dict(
                        issuer_id=ticker,
                        session=str(day),
                        open=100,
                        close=close,
                        adjustment_basis="adjusted_open_and_close",
                    )
                )
        day += timedelta(days=1)
    return evaluate(approvals, reviews, market, datetime(2026, 1, 5, 18, tzinfo=NY))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true", required=True)
    args = parser.parse_args()
    if args.synthetic:
        rows = synthetic_rows()
        previous = WeekAudit(
            monday=date(2025, 12, 22),
            expected=5,
            failed=0,
            eligible=0,
            approved=0,
            missed=0,
            withdrawn=0,
            unrated=0,
        )
        week = WeekAudit(
            monday=date(2025, 12, 29),
            expected=5,
            failed=0,
            eligible=2,
            approved=1,
            missed=1,
            withdrawn=0,
            unrated=1,
            repeats=0,
            fallbacks=1,
            median_lag_seconds=600,
            main_miss="grouping",
        )
        print(
            json.dumps(
                {
                    "cohort": "synthetic",
                    "as_of": "2026-01-05T18:00:00-05:00",
                    "signals": len(rows) // 3,
                    "summary": scorecard(rows),
                    "weekly_preview": weekly_text(week, previous),
                    "monthly_preview": monthly_text(rows, "2025-12"),
                },
                indent=2,
                allow_nan=False,
            )
        )


if __name__ == "__main__":
    main()
