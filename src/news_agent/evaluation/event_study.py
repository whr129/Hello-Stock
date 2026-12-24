"""Retrospective research only. Score dated public releases before joining market outcomes."""

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from news_agent.alerts.openai_decision import OpenAIDecisionClient
from news_agent.settings import get_settings
from news_agent.v2.models import MarketObservation
from news_agent.v2.pilot_sources import ISSUER_FEEDS, issuer_release_url
from news_agent.v2.replay import MAX_FILE_BYTES, _validate, outcome, timestamp
from news_agent.v2.scoring import (
    PROMPT_VERSION,
    input_digest,
    request_reservation,
    research_payload,
    validated_materiality,
)

MAX_EVENTS = 500
MAX_BUDGET = Decimal("2.00")
DELAY = timedelta(minutes=15)
NY = ZoneInfo("America/New_York")


def records(path: Path) -> list[dict]:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Input exceeds 10 MB")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if not 1 <= len(rows) <= MAX_EVENTS or len({r["url"] for r in rows}) != len(rows):
        raise ValueError("Expected 1–500 distinct release URLs")
    return rows


def release_time(row: dict) -> datetime:
    ticker = row["ticker"]
    if ticker not in ISSUER_FEEDS or not issuer_release_url(ticker, row["url"]):
        raise ValueError("Expected an approved issuer release URL")
    if row["kind"] not in {"earnings", "other"} or type(row["date_only"]) is not bool:
        raise ValueError("Supply the event category and date precision before scoring")
    stamp = timestamp(row["published_at"])
    if row["date_only"]:
        stamp = stamp.astimezone(NY).replace(hour=23, minute=59, second=0, microsecond=0)
    return stamp.astimezone(UTC)


def payload(row: dict, index: int) -> dict:
    stamp = release_time(row)
    if not 0 < len(row["title"].strip()) <= 512 or not 30 <= len(row["text"].strip()) <= 800:
        raise ValueError("Expected a release headline and a public excerpt of 30–800 characters")
    if stamp + DELAY > datetime.now(UTC):
        raise ValueError("Future release")
    observation = MarketObservation(
        id=index,
        revision=1,
        title=row["title"],
        url=row["url"],
        excerpt=row["text"],
        published_at=stamp,
        observed_at=stamp + DELAY,
    )
    # No label, price, subsequent release or outcome is part of the model input.
    return research_payload("issuer_release", {ISSUER_FEEDS[row["ticker"]][2]}, [observation])


def private_file(path: Path):
    return os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w")


async def score(path: Path, destination: Path | None) -> dict:
    rows = records(path)
    inputs = [payload(row, i) for i, row in enumerate(rows, 1)]
    reserved = sum(request_reservation(item, 0) for item in inputs)
    if reserved > MAX_BUDGET:
        raise ValueError("Batch exceeds $2 reservation")
    result = {"events": len(rows), "reserved_usd": float(reserved), "live": bool(destination)}
    if destination is None:
        return result
    key = get_settings().openai_api_key
    if not key:
        raise ValueError("Missing OpenAI key")
    spent = Decimal("0")
    with private_file(destination) as out:
        async with OpenAIDecisionClient(key) as client:
            for row, item in zip(rows, inputs, strict=True):
                if spent + request_reservation(item, 0) > MAX_BUDGET:
                    raise RuntimeError("Budget exhausted")
                decision = await client.assess(item, tickers=())
                value, probabilities = validated_materiality(decision)
                spent += Decimal(str(decision.usage.cost_usd))
                record = {k: row[k] for k in ("ticker", "published_at", "date_only", "url", "kind")}
                record.update(
                    digest=input_digest(item),
                    model=decision.model,
                    prompt=PROMPT_VERSION,
                    materiality=value,
                    probabilities=probabilities,
                    usd=decision.usage.cost_usd,
                )
                print(json.dumps(record), file=out, flush=True)
    return {**result, "estimated_usd": float(spent)}


def load_market(prices: Path, sessions: Path, benchmark: str) -> dict:
    if max(prices.stat().st_size, sessions.stat().st_size) > MAX_FILE_BYTES:
        raise ValueError("Market file exceeds 10 MB")
    with sessions.open() as f:
        calendar = [
            dict(session=r["date"], open_at=r["open_utc"], close_at=r["close_utc"])
            for r in csv.DictReader(f)
        ]
    if not calendar:
        raise ValueError("Empty market calendar")
    for s in calendar:
        day = date.fromisoformat(s["session"])
        if any(timestamp(s[k]).astimezone(NY).date() != day for k in ("open_at", "close_at")):
            raise ValueError("Session must match its New York date")
    with prices.open() as f:
        quotes = [
            dict(
                issuer_id=r["ticker"],
                session=r["date"],
                open=float(r["open"]),
                close=float(r["close"]),
                adjustment_basis="adjusted_open_and_close",
            )
            for r in csv.DictReader(f)
        ]
    data = dict(prices=quotes, sessions=calendar, benchmark_issuer_id=benchmark)
    _validate({**data, "cutoffs": [calendar[0]["open_at"]]})
    if {q["session"] for q in quotes if q["issuer_id"] == benchmark} != {
        s["session"] for s in calendar
    }:
        raise ValueError("Benchmark calendar mismatch")
    return data


def cohort(rows: list[dict], market: dict, split: date) -> pd.DataFrame:
    """Match each issuer once per next open. Never use the strongest observed move."""
    quotes = {(q["issuer_id"], q["session"]): q for q in market["prices"]}
    sessions = market["sessions"]
    previous = {b["session"]: a for a, b in zip(sessions, sessions[1:], strict=False)}
    if len({(r["model"], r["prompt"]) for r in rows}) != 1:
        raise ValueError("Mixed model or prompt versions")
    observations = []
    for r in rows:
        published = release_time(r)
        cutoff = published + DELAY
        probs = r["probabilities"]
        if (
            set(probs) != {"0", "1", "2", "3"}
            or not all(0 <= p <= 1 for p in probs.values())
            or not math.isclose(sum(probs.values()), 1, abs_tol=1e-6)
            or not math.isclose(
                sum(int(k) * p for k, p in probs.items()), r["materiality"], abs_tol=1e-6
            )
        ):
            raise ValueError("Invalid recorded distribution")
        ticker = r["ticker"]
        first = outcome(market, ticker, cutoff, 1, price_index=quotes)
        if "gap" in first or cutoff < timestamp(sessions[0]["open_at"]):
            continue
        start = first["start_session"]
        session = date.fromisoformat(start)
        if cutoff.astimezone(NY).date() < split <= session:
            continue
        fifth = outcome(market, ticker, cutoff, 5, price_index=quotes)
        five = fifth.get("relative_return")
        if five is not None and session < split <= date.fromisoformat(fifth["end_session"]):
            five = None
        gap = None
        prior = previous.get(start)
        if prior and not r["date_only"] and published >= timestamp(prior["close_at"]):
            names = (ticker, market["benchmark_issuer_id"])
            if all((name, prior["session"]) in quotes for name in names):
                stock, index = [
                    quotes[name, start]["open"] / quotes[name, prior["session"]]["close"]
                    for name in names
                ]
                gap = abs(stock - index)
        observations.append(
            dict(
                ticker=ticker,
                session=start,
                split="test" if session >= split else "development",
                # Keep mathematically equal probability sums tied when ranking.
                expected=round(r["materiality"], 10),
                tail=round(probs["2"] + probs["3"], 10),
                earnings=int(r["kind"] == "earnings"),
                imprecise=r["date_only"],
                day=abs(first["relative_return"]),
                signed=first["relative_return"],
                five=abs(five) if five is not None else None,
                overnight=gap,
            )
        )
    if not observations:
        raise ValueError("No complete one-session outcomes")
    return (
        pd.DataFrame(observations)
        .groupby(["split", "ticker", "session"], as_index=False)
        .agg(
            expected=("expected", "max"),
            tail=("tail", "max"),
            earnings=("earnings", "max"),
            imprecise=("imprecise", "max"),
            day=("day", "first"),
            signed=("signed", "first"),
            five=("five", "first"),
            overnight=("overnight", lambda v: v.iloc[0] if v.notna().all() else None),
            releases=("ticker", "size"),
        )
    )


def correlations(frame: pd.DataFrame, column: str) -> dict:
    sample = frame.dropna(subset=[column])
    metrics = {"n": len(sample)}
    for rule in ("expected", "tail", "earnings"):
        x, y = sample[rule], sample[column]
        metrics[rule] = (
            round(x.rank().corr(y.rank()), 5) if x.nunique() > 1 and y.nunique() > 1 else None
        )
    return metrics


def interval(frame: pd.DataFrame) -> dict:
    """Paired, week-block percentile interval. Recompute tied ranks in each resample."""
    from random import Random

    rng = Random(42)
    weeks = {}
    for i, session in enumerate(frame["session"]):
        weeks.setdefault(date.fromisoformat(session).isocalendar()[:2], []).append(i)
    groups = list(weeks.values())
    diffs = []
    if len(groups) >= 2:
        for _ in range(1000):
            idx = [i for group in rng.choices(groups, k=len(groups)) for i in group]
            rho = correlations(frame.iloc[idx], "day")
            if rho["tail"] is not None and rho["expected"] is not None:
                diffs.append(rho["tail"] - rho["expected"])
    return {
        "weeks": len(groups),
        "valid_draws": len(diffs),
        "tail_minus_expected_95": pd.Series(diffs).quantile([0.025, 0.975]).tolist()
        if diffs
        else None,
    }


def summarize(frame: pd.DataFrame) -> dict:
    top = frame.expected.rank(ascending=False) <= math.ceil(len(frame) / 4)
    groups = {}
    for label, rows in (("top_quarter", frame[top]), ("rest", frame[~top])):
        groups[label] = dict(
            n=len(rows),
            mean_day=rows.day.mean() if len(rows) else None,
            median_day=rows.day.median() if len(rows) else None,
        )
    return {
        "n": len(frame),
        "at_least_two": int((frame.expected >= 2).sum()),
        "mean_level": frame.expected.mean(),
        "mean_signed": frame.signed.mean(),
        "outcomes": {key: correlations(frame, key) for key in ("day", "five", "overnight")},
        "exact_time_only": correlations(frame[~frame.imprecise], "day"),
        "by_release_type": {
            label: correlations(frame[frame.earnings == value], "day")
            for value, label in ((0, "other"), (1, "earnings"))
        },
        "thresholds": {
            label: {
                "selected": int(mask.sum()),
                "mean_day": frame[mask].day.mean() if mask.any() else None,
                "rest_mean_day": frame[~mask].day.mean() if not mask.all() else None,
            }
            for label, mask in (
                ("expected_1.5", frame.expected >= 1.5),
                ("expected_1.75", frame.expected >= 1.75),
                ("expected_2", frame.expected >= 2),
                ("tail_0.5", frame["tail"] >= 0.5),
            )
        },
        "paired": interval(frame),
        **groups,
        "companies": {
            ticker: {
                **correlations(group, "day"),
                "mean_level": group.expected.mean(),
                "mean_day": group.day.mean(),
            }
            for ticker, group in frame.groupby("ticker")
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scoring = commands.add_parser("score")
    scoring.add_argument("events", type=Path)
    scoring.add_argument("--live-output", type=Path, help="Enable paid scoring into a new file")
    analysis = commands.add_parser("analyze")
    analysis.add_argument("scores", type=Path)
    analysis.add_argument("prices", type=Path)
    analysis.add_argument("sessions", type=Path)
    analysis.add_argument("output", type=Path)
    analysis.add_argument("--benchmark", default="QQQ")
    analysis.add_argument("--split", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if args.command == "score":
        print(json.dumps(asyncio.run(score(args.events, args.live_output)), indent=2))
        return
    rows = records(args.scores)
    frame = cohort(rows, load_market(args.prices, args.sessions, args.benchmark), args.split)
    if set(frame.split) != {"development", "test"}:
        raise ValueError("Expected observations on both sides of the frozen split")
    result = {
        "benchmark": args.benchmark,
        "split": args.split.isoformat(),
        "model": rows[0]["model"],
        "prompt": rows[0]["prompt"],
        "input_sha256": {
            k: hashlib.sha256(getattr(args, k).read_bytes()).hexdigest()
            for k in ("scores", "prices", "sessions")
        },
        "releases": len(rows),
        "unmatched": len(rows) - int(frame.releases.sum()),
        "combined": int(frame.releases.sum()) - len(frame),
        "estimated_usd": sum(r["usd"] for r in rows),
        "samples": {k: summarize(group) for k, group in frame.groupby("split")},
    }
    rendered = json.dumps(result, indent=2, allow_nan=False)
    with private_file(args.output) as f:
        print(rendered, file=f)


if __name__ == "__main__":
    main()
