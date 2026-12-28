"""Measure frozen theme baskets offline. The Telegram option prints a private preview only."""

import argparse
import json
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from statistics import mean, median
from typing import Literal

from pydantic import Field, model_validator

from news_agent.evaluation.event_study import NY, load_market
from news_agent.v2.replay import MAX_FILE_BYTES, number, timestamp

from . import Record

HORIZONS = (30, 90, 180)


class Signal(Record):
    id: str = Field(min_length=1)
    signal_at: str
    direction: Literal["up", "down", "mixed"]
    members: list[str]
    sector: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_signal(self):
        timestamp(self.signal_at)
        if len(set(self.members)) != len(self.members) or any(not m for m in self.members):
            raise ValueError("Freeze distinct member IDs per theme")
        return self


def measure(signals: list[Signal], market: dict, as_of: datetime) -> list[dict]:
    """Account for missing and immature observations separately from measured returns."""
    if as_of.tzinfo is None or len({s.id for s in signals}) != len(signals):
        raise ValueError("Provide an aware cutoff and one signal per mechanism")
    calendar = []
    for session in market["sessions"]:
        d = date.fromisoformat(session["session"])
        opened, closed = timestamp(session["open_at"]), timestamp(session["close_at"])
        if (
            opened >= closed
            or any(t.astimezone(NY).date() != d for t in (opened, closed))
            or (calendar and calendar[-1][0] >= d)
        ):
            raise ValueError("Expected one ordered regular session per New York trading date")
        calendar.append((d, opened, closed))
    prices = {}
    for q in market["prices"]:
        if "known_at" in q and timestamp(q["known_at"]) > as_of:
            continue
        key = q["issuer_id"], q["session"]
        if (
            key in prices
            or not number(q["open"])
            or not number(q["close"])
            or q.get("adjustment_basis", "adjusted_open_and_close") != "adjusted_open_and_close"
        ):
            raise ValueError("Expected one positive adjusted price per issuer and date")
        prices[key] = q
    benchmark = market["benchmark_issuer_id"]
    results = []
    for signal in signals:
        at = timestamp(signal.signal_at)
        if at > as_of:
            continue
        start = next((d for d, opened, _ in calendar if opened > at), None)
        day = at.astimezone(NY).date()
        if signal.sector == benchmark or {signal.sector, benchmark}.intersection(signal.members):
            raise ValueError("Keep the two references distinct and outside the basket")
        for days in HORIZONS:
            target = day + timedelta(days=days)
            end = next(((d, closed) for d, _, closed in calendar if d >= target), None)
            row = dict(
                id=signal.id,
                signal_day=str(day),
                days=days,
                direction=signal.direction,
                sector=signal.sector,
                benchmark=benchmark,
                members=len(signal.members),
                target=str(target),
            )
            results.append(row)
            # Group business reviews by actual session close even for unscored baskets.
            if end and end[1] <= as_of and day >= calendar[0][0]:
                row.update(exit=str(end[0]), closed_at=end[1].isoformat())
            if not signal.members or signal.direction == "mixed":
                row["status"] = "unscored"
                continue
            if not calendar or day < calendar[0][0]:
                row["status"] = "calendar_gap"
                continue
            if target > as_of.astimezone(NY).date() or (end and end[1] > as_of):
                row["status"] = "pending"
                continue
            if not start or not end:
                row["status"] = "calendar_gap"
                continue
            row.update(entry=str(start), exit=str(end[0]))
            symbols = [*signal.members, signal.sector, benchmark]
            if any((ticker, str(d)) not in prices for ticker in symbols for d in (start, end[0])):
                row["status"] = "price_gap"
                continue
            # Exact ratios avoid awarding a hit to a flat or benchmark-tied basket.
            returns = [
                Fraction(str(prices[ticker, str(end[0])]["close"]))
                / Fraction(str(prices[ticker, str(start)]["open"]))
                - 1
                for ticker in symbols
            ]
            basket = mean(returns[:-2])
            sign = 1 if signal.direction == "up" else -1
            row.update(
                status="measured",
                basket=float(basket),
                sector_return=float(returns[-2]),
                benchmark_return=float(returns[-1]),
                sector_excess=float(basket - returns[-2]),
                benchmark_excess=float(basket - returns[-1]),
                signed_sector_excess=float(sign * (basket - returns[-2])),
                signed_benchmark_excess=float(sign * (basket - returns[-1])),
                signed_sector_vs_benchmark=float(sign * (returns[-2] - returns[-1])),
                direction_hit=sign * basket > 0,
            )
    return results


def summarize(rows: list[dict]) -> list[dict]:
    totals = []
    for days in HORIZONS:
        window = [r for r in rows if r["days"] == days]
        measured = [r for r in window if r["status"] == "measured"]
        totals.append(
            dict(
                days=days,
                measured=len(measured),
                pending=sum(r["status"] == "pending" for r in window),
                unscored=sum(r["status"] == "unscored" for r in window),
                gaps=sum(r["status"].endswith("_gap") for r in window),
                direction_hits=sum(r["direction_hit"] for r in measured),
                sector_hits=sum(r["signed_sector_excess"] > 0 for r in measured),
                sector_trend_hits=sum(r["signed_sector_vs_benchmark"] > 0 for r in measured),
                benchmark_hits=sum(r["signed_benchmark_excess"] > 0 for r in measured),
                median_signed_sector_excess=(
                    median(r["signed_sector_excess"] for r in measured) if measured else None
                ),
            )
        )
    return totals


def preview(
    rows: list[dict], as_of: datetime, benchmark: str, weekly_pack: Path | None = None
) -> str:
    """One completed week. Add month-end results once, on the first Monday."""
    today = as_of.astimezone(NY).date()
    end = today - timedelta(days=today.weekday())
    start = end - timedelta(days=7)
    signals = [r for r in rows if r["days"] == 30 and str(start) <= r["signal_day"] < str(end)]
    lines = [
        f"Theme review · {start} to {end - timedelta(days=1)}",
        f"New signals {len(signals)} · without directional basket "
        f"{sum(r['status'] == 'unscored' for r in signals)}",
    ]
    if weekly_pack:
        from . import themes
        from .__main__ import load_pack

        manifest, _, groups = load_pack(weekly_pack)
        cases = [pair for _, pair in groups["themes"]]
        if not cases or any(
            not start <= timestamp(label["cutoff"]).astimezone(NY).date() < end
            for label, _ in cases
        ):
            raise ValueError("Weekly theme review needs this completed week's cutoffs")
        quality = themes.score(cases)
        lines.append(f"{manifest.split} · {manifest.system}")
        lines.append(
            f"Verified {quality['correct_approvals']} of {quality['approvals']} approvals"
            f" · missed {quality['eligible'] - quality['correct_approvals']} eligible"
            f" · missed suspensions {quality['missed_suspensions']}"
        )
    else:
        lines.append("Independent review pending")
    if end.day <= 7:
        last = end.replace(day=1) - timedelta(days=1)
        month = str(last)[:7]
        due = [r for r in rows if r.get("exit", "").startswith(month)]
        lines.append(f"{month} · outcomes due · direction-adjusted")
        for result in summarize(due):
            n = result["measured"]
            excess = result["median_signed_sector_excess"]
            score = (
                f"vs sector {result['sector_hits']}/{n} ({100 * excess:+.1f} pp median)"
                f" · {benchmark} {result['benchmark_hits']}/{n}"
                if n
                else "no measured cases"
            )
            lines.append(
                f"{result['days']}d · {score} · gaps {result['gaps']} · "
                f"unscored {result['unscored']}"
            )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("signals", type=Path)
    parser.add_argument("prices", type=Path)
    parser.add_argument("sessions", type=Path)
    parser.add_argument("--benchmark", required=True)
    parser.add_argument("--as-of", required=True, type=timestamp)
    parser.add_argument("--telegram-preview", action="store_true")
    parser.add_argument(
        "--weekly-pack", type=Path, help="Adjudicated theme cases for the closed week"
    )
    args = parser.parse_args()
    stage = "signals"
    try:
        if args.signals.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("Signal file exceeds 10 MB")
        signals = [
            Signal.model_validate_json(line) for line in args.signals.read_bytes().splitlines()
        ]
        stage = "prices and calendar"
        market = load_market(args.prices, args.sessions, args.benchmark)
        stage = "theme baskets"
        rows = measure(signals, market, args.as_of)
        if args.telegram_preview:
            stage = "weekly review"
            print(preview(rows, args.as_of, args.benchmark, args.weekly_pack))
        else:
            print(
                json.dumps(
                    {"summary": summarize(rows), "outcomes": rows}, indent=2, allow_nan=False
                )
            )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # Validation errors can contain full private rows, including identifiers.
        parser.error(f"Cannot evaluate {stage} ({type(exc).__name__})")


if __name__ == "__main__":
    main()
