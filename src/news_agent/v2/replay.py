"""Bounded offline replay of exported evidence, recorded assessments and session prices."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import mean, stdev
from typing import Any

from news_agent.v2.event_status import EventStatus

MAX_FILE_BYTES = 10_000_000
MAX_ROWS = 50_000
STRATEGIES = ("attention", "distinct_events", "recorded_materiality")


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Replay timestamps require a timezone")
    return parsed.astimezone(UTC)


def number(value: Any, *, minimum: float = 0, maximum: float = math.inf) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Expected a finite numeric value")
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError("Numeric value outside replay bounds")
    return float(value)


def load_dataset(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Replay export exceeds 10 MB")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("Replay export must be a JSON object")
    return value


def _label_id(row: dict) -> tuple:
    revision = row.get("revision", 1)
    if type(revision) is not int or revision < 1:
        raise ValueError("Label revisions must be positive integers")
    cutoff = timestamp(row["cutoff"]) if "cutoff" in row else None
    return (row["event_key"], revision, cutoff)


def _validate(data: dict[str, Any]) -> None:
    fields = (
        "cutoffs",
        "events",
        "assessments",
        "attention",
        "sessions",
        "prices",
        "labels",
        "rosters",
        "snapshots",
    )
    if any(not isinstance(data.get(field, []), list) for field in fields):
        raise ValueError("Replay collections must be arrays")
    if sum(len(data.get(field, [])) for field in fields) > MAX_ROWS:
        raise ValueError("Replay export exceeds 50,000 records")
    if not data.get("cutoffs") or len(data["cutoffs"]) > 500:
        raise ValueError("Provide between 1 and 500 explicit cutoffs")
    cutoffs = [timestamp(c) for c in data["cutoffs"]]
    if cutoffs != sorted(set(cutoffs)):
        raise ValueError("Cutoffs must be unique and increasing")
    for collection, keys in (
        ("events", ("event_key", "revision")),
        ("prices", ("issuer_id", "session")),
        ("sessions", ("session",)),
    ):
        identities = [tuple(row[k] for k in keys) for row in data.get(collection, [])]
        if len(set(identities)) != len(identities):
            raise ValueError(f"Duplicate {collection} identity")
    label_ids = [_label_id(label) for label in data.get("labels", [])]
    if len(label_ids) != len(set(label_ids)):
        raise ValueError("Duplicate labels identity")
    snapshots = data.get("snapshots", [])
    frozen = {timestamp(snapshot["cutoff"]) for snapshot in snapshots}
    if len(frozen) != len(snapshots) or not frozen.issubset(cutoffs):
        raise ValueError("Unmatched or duplicate snapshot")
    count = sum(len(data.get(field, [])) for field in fields)
    for snapshot in snapshots:
        if timestamp(snapshot["window_start"]) >= timestamp(snapshot["cutoff"]):
            raise ValueError("Invalid snapshot interval")
        refs = snapshot["references"]
        count += len(refs)
        if count > MAX_ROWS or len({r["event_key"] for r in refs}) != len(refs):
            raise ValueError("Too many or duplicate snapshot references")
        for ref in refs:
            if type(ref["review_eligible"]) is not bool:
                raise ValueError("Snapshot eligibility must be explicit")
            if ref.get("assessed_at") and timestamp(ref["assessed_at"]) > timestamp(
                snapshot["cutoff"]
            ):
                raise ValueError("Future snapshot assessment")
    previous_close = None
    for row in data.get("sessions", []):
        opened, closed = timestamp(row["open_at"]), timestamp(row["close_at"])
        if closed <= opened or previous_close is not None and opened <= previous_close:
            raise ValueError("Regular sessions must be ordered and nonoverlapping")
        previous_close = closed
    for price in data.get("prices", []):
        if not number(price["open"]) or not number(price["close"]):
            raise ValueError("Prices must be positive")
        if not price.get("adjustment_basis"):
            raise ValueError("Prices require an explicit consistent adjustment basis")
    for event in data.get("events", []):
        if (
            not isinstance(event["revision"], int)
            or isinstance(event["revision"], bool)
            or event["revision"] < 1
        ):
            raise ValueError("Event revisions must be positive integers")
        for field in ("known_at", "published_at", "observed_at"):
            timestamp(event[field])
        EventStatus.historical(event["status"])
    for roster in data.get("rosters", []):
        timestamp(roster["known_at"])
        timestamp(roster["effective_at"])
        ids = [member["issuer_id"] for member in roster["members"]]
        if len(ids) != len(set(ids)) or len(ids) > 500:
            raise ValueError("Roster must contain at most 500 unique issuers")
    for label in data.get("labels", []):
        if any(
            field in label and type(label[field]) is not bool for field in ("critical", "useful")
        ):
            raise ValueError("Evaluation labels must be explicit booleans")
    for assessment in data.get("assessments", []):
        timestamp(assessment["assessed_at"])
        if assessment.get("materiality") is not None:
            number(assessment["materiality"], maximum=3)
        if assessment.get("cost_usd") is not None:
            number(assessment["cost_usd"])
    for attention in data.get("attention", []):
        timestamp(attention["known_at"])
        number(attention["score"])


def outcome(
    data: dict[str, Any],
    issuer_id: str,
    cutoff: datetime,
    horizon: int,
    *,
    price_index: dict | None = None,
) -> dict[str, Any]:
    """First strictly subsequent regular-session open through session N's close."""
    if horizon not in (1, 5):
        raise ValueError("Supported outcome windows are one or five sessions")
    sessions = [s for s in data.get("sessions", []) if timestamp(s["open_at"]) > cutoff]
    if len(sessions) < horizon:
        return {"gap": "missing_future_sessions"}
    start, end = sessions[0], sessions[horizon - 1]
    prices = (
        price_index
        if price_index is not None
        else {(p["issuer_id"], p["session"]): p for p in data.get("prices", [])}
    )
    benchmark = data.get("benchmark_issuer_id")
    rows = [
        prices.get((issuer, session["session"]))
        for issuer in (issuer_id, benchmark)
        for session in (start, end)
    ]
    if any(row is None for row in rows):
        return {"gap": "missing_issuer_or_benchmark_prices"}
    if len({row["adjustment_basis"] for row in rows}) != 1:
        return {"gap": "inconsistent_price_adjustment"}
    stock_start, stock_end, market_start, market_end = rows
    stock_return = stock_end["close"] / stock_start["open"] - 1
    market_return = market_end["close"] / market_start["open"] - 1
    relative = stock_return - market_return
    return {
        "start_session": start["session"],
        "end_session": end["session"],
        "issuer_return": stock_return,
        "benchmark_return": market_return,
        "relative_return": relative,
        "absolute_relative_return": abs(relative),
    }


def replay(data: dict[str, Any], *, top_k: int = 10) -> dict[str, Any]:
    _validate(data)
    if not 1 <= top_k <= 10:
        raise ValueError("Audit ranking size must be between 1 and 10")
    price_index = {(p["issuer_id"], p["session"]): p for p in data.get("prices", [])}
    days = []
    reviews = {_label_id(r): r for r in data.get("labels", [])}
    snapshots = {timestamp(r["cutoff"]): r for r in data.get("snapshots", [])}
    prior = None
    for raw_cutoff in data["cutoffs"]:
        cutoff = timestamp(raw_cutoff)
        snapshot = snapshots.get(cutoff)
        frozen = "snapshots" in data
        gaps = []
        if frozen and snapshot is None:
            gaps.append("snapshot_unavailable")
        if snapshot and snapshot.get("incomplete"):
            gaps.append("incomplete_snapshot")
        refs = {(r["event_key"], r["revision"]): r for r in (snapshot or {}).get("references", [])}
        boundary = timestamp(snapshot["window_start"]) if snapshot else cutoff - timedelta(days=1)
        cost_start = prior or boundary
        prior = cutoff
        roster_choices = [
            r
            for r in data.get("rosters", [])
            if timestamp(r["known_at"]) <= cutoff
            and timestamp(r["effective_at"]) <= cutoff
            and (not frozen or (snapshot and snapshot["list_version"] == r.get("list_version")))
        ]
        roster = max(
            roster_choices,
            key=lambda r: (timestamp(r["effective_at"]), timestamp(r["known_at"])),
            default=None,
        )
        members = {r["issuer_id"]: r for r in roster["members"]} if roster else {}
        latest = {}
        excluded_history = 0
        for event in data.get("events", []):
            if frozen:
                ref = refs.get((event["event_key"], event["revision"]))
                if ref is None:
                    continue
                event = event | {"review_eligible": ref["review_eligible"]}
            if any(
                timestamp(event[t]) > cutoff for t in ("known_at", "published_at", "observed_at")
            ):
                continue
            if event.get("public") is not True or event.get("historical_partial"):
                excluded_history += 1
                continue
            previous = latest.get(event["event_key"])
            if previous is None or event["revision"] > previous["revision"]:
                latest[event["event_key"]] = event
        changes = [e for e in latest.values() if boundary < timestamp(e["known_at"]) <= cutoff]
        if frozen and len(changes) != len(refs):
            gaps.append("incomplete_event_references")
        labels = {
            e["event_key"]: reviews.get(
                (e["event_key"], e["revision"], cutoff),
                reviews.get((e["event_key"], e["revision"], None), {}),
            )
            for e in changes
            if EventStatus.historical(e["status"]) == EventStatus.ACTIVE
        }
        reviewed = sum("critical" in label for label in labels.values())
        complete = bool(labels) and reviewed == len(labels) and not gaps
        active = [
            e for e in changes if e["status"] == "active" and e.get("review_eligible") is True
        ]
        assessed = {}
        costs, unknown_costs = 0.0, 0
        for row in data.get("assessments", []):
            if timestamp(row["assessed_at"]) > cutoff:
                continue
            if cost_start < timestamp(row["assessed_at"]):
                if row.get("cost_usd") is None:
                    unknown_costs += 1
                else:
                    costs += row["cost_usd"]
            identity = (row["event_key"], row["revision"])
            if frozen:
                ref = refs.get(identity)
                if (
                    not ref
                    or not ref.get("assessed_at")
                    or timestamp(ref["assessed_at"]) != timestamp(row["assessed_at"])
                    or ref.get("assessment_id") != row.get("assessment_id")
                ):
                    continue
            if row.get("materiality") is not None and row.get("status") == "completed":
                previous = assessed.get(identity)
                if previous is None or timestamp(previous["assessed_at"]) < timestamp(
                    row["assessed_at"]
                ):
                    assessed[identity] = row
        if any(r.get("assessed_at") and key not in assessed for key, r in refs.items()):
            gaps.append("incomplete_assessment_references")
        attention = {}
        for row in data.get("attention", []):
            if boundary < timestamp(row["known_at"]) <= cutoff:
                previous = attention.get(row["issuer_id"])
                if previous is None or timestamp(previous["known_at"]) < timestamp(row["known_at"]):
                    attention[row["issuer_id"]] = row
        issuer_events = {
            issuer: [e for e in active if issuer in e["issuer_ids"]] for issuer in members
        }
        rankings = {}
        critical = {
            e["event_key"]
            for e in changes
            if e["status"] == "active" and labels.get(e["event_key"], {}).get("critical") is True
        }
        for strategy in STRATEGIES:
            ranked = []
            for issuer, member in members.items():
                events = issuer_events[issuer]
                recorded = [
                    assessed[(e["event_key"], e["revision"])]["materiality"]
                    for e in events
                    if (e["event_key"], e["revision"]) in assessed
                ]
                score = (
                    attention.get(issuer, {}).get("score")
                    if strategy == "attention"
                    else len(events)
                    if strategy == "distinct_events"
                    else max(recorded, default=None)
                )
                if score is None or strategy == "distinct_events" and score == 0:
                    continue
                ranked.append(
                    {
                        "issuer_id": issuer,
                        "ticker": member.get("ticker", issuer),
                        "industry": member["industry"],
                        "score": score,
                        "event_keys": sorted({e["event_key"] for e in events}),
                        "evidence": [v for e in events for v in e.get("evidence", [])],
                    }
                )
            ranked.sort(key=lambda r: (-r["score"], r["issuer_id"]))
            selected = ranked[:top_k]
            for item in selected:
                item["outcomes"] = {
                    str(n): outcome(
                        data,
                        item["issuer_id"],
                        cutoff,
                        n,
                        price_index=price_index,
                    )
                    for n in (1, 5)
                }
            mentions = [key for row in selected for key in row["event_keys"]]
            seen = set(mentions)
            usefulness = [
                any(labels[k].get("useful") is True for k in row["event_keys"] if k in labels)
                for row in selected
                if any(type(labels.get(k, {}).get("useful")) is bool for k in row["event_keys"])
            ]
            misses = sorted(critical - seen)
            rankings[strategy] = {
                "items": selected,
                "labeled_items": len(usefulness),
                "useful_items": sum(usefulness),
                "useful_fraction": sum(usefulness) / len(usefulness) if usefulness else None,
                "critical_misses": misses if complete else None,
                "observed_critical_misses": misses if reviewed else None,
                "misses_by_industry": {
                    industry: sum(
                        1 for k in misses if labels[k].get("industry", "unknown") == industry
                    )
                    for industry in sorted({labels[k].get("industry", "unknown") for k in misses})
                },
                "duplicate_event_fraction": (len(mentions) - len(seen)) / len(mentions)
                if mentions
                else None,
            }
        if not roster:
            gaps.append("roster_unavailable")
        if excluded_history:
            gaps.append("excluded_private_or_partial_history")
        for strategy in STRATEGIES:
            if not rankings[strategy]["items"]:
                gaps.append("missing_ranking:" + strategy)
        unscored = [
            e["event_key"] for e in active if (e["event_key"], e["revision"]) not in assessed
        ]
        if unscored:
            gaps.append("incomplete_recorded_assessments")
        days.append(
            {
                "cutoff": raw_cutoff,
                "window_start": boundary.isoformat(),
                "cost_window_start": cost_start.isoformat(),
                "run_id": (snapshot or {}).get("run_id"),
                "coverage": (snapshot or {}).get("coverage"),
                "critical_coverage": {"reviewed": reviewed, "expected": len(labels)},
                "comparable": not gaps,
                "gaps": gaps,
                "rankings": rankings,
                "unscored_event_keys": sorted(unscored),
                "cost_usd": costs,
                "unknown_cost_records": unknown_costs,
                "corrections": [
                    {"event_key": e["event_key"], "revision": e["revision"], "status": e["status"]}
                    for e in changes
                    if e["revision"] > 1
                ],
                "later_revisions": [
                    {
                        "event_key": e["event_key"],
                        "revision": e["revision"],
                        "known_at": e["known_at"],
                        "status": e["status"],
                    }
                    for e in data.get("events", [])
                    if e["event_key"] in latest
                    and timestamp(e["known_at"]) > cutoff
                    and e.get("public") is True
                ],
            }
        )
    return {
        "schema_version": 2,
        "offline": True,
        "dataset_digest": hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(),
        "paired_cutoffs": [d["cutoff"] for d in days if d["comparable"]],
        "missing_cutoffs": [
            {"cutoff": d["cutoff"], "gaps": d["gaps"]} for d in days if not d["comparable"]
        ],
        "days": days,
        "paired_summary": paired_summary(days),
        "limitations": [
            "Association, not causal or trading performance.",
            "Price outcomes exclude the gap before the next regular-session open.",
            "Labels and future prices are evaluation-only; no ranking uses them.",
            "Duplicate fraction counts repeated event references across selected issuers.",
        ],
    }


def paired_summary(days: list[dict]) -> dict[str, Any]:
    """All strategy comparisons use the same complete days; outcomes keep coverage counts."""
    paired = [day for day in days if day["comparable"]]
    summaries = {}
    for strategy in STRATEGIES:
        daily = [day["rankings"][strategy] for day in paired]
        usefulness = [row["useful_fraction"] for row in daily if row["useful_fraction"] is not None]
        total_useful = sum(row["useful_items"] for row in daily)
        metrics = {
            "days": len(paired),
            "labeled_days": len(usefulness),
            "mean_daily_useful_fraction": mean(usefulness) if usefulness else None,
            "critical_labeled_days": sum(row["critical_misses"] is not None for row in daily),
            "critical_misses": sum(len(row["critical_misses"] or []) for row in daily)
            if daily and all(row["critical_misses"] is not None for row in daily)
            else None,
            "observed_research_cost_usd": sum(day["cost_usd"] for day in paired),
            "unknown_cost_records": sum(day["unknown_cost_records"] for day in paired),
        }
        metrics["research_cost_per_useful_item"] = (
            metrics["observed_research_cost_usd"] / total_useful
            if strategy == "recorded_materiality"
            and total_useful
            and not metrics["unknown_cost_records"]
            else None
        )
        metrics["outcomes"] = {}
        for horizon in ("1", "5"):
            values = [item["outcomes"][horizon] for row in daily for item in row["items"]]
            known = [value for value in values if "gap" not in value]
            metrics["outcomes"][horizon] = {
                "observed": len(known),
                "missing": len(values) - len(known),
                "mean_signed_relative_return": mean(v["relative_return"] for v in known)
                if known
                else None,
                "mean_absolute_relative_return": mean(v["absolute_relative_return"] for v in known)
                if known
                else None,
            }
        summaries[strategy] = metrics
    differences = {}
    for baseline in STRATEGIES[:2]:
        values = [
            day["rankings"]["recorded_materiality"]["useful_fraction"]
            - day["rankings"][baseline]["useful_fraction"]
            for day in paired
            if day["rankings"]["recorded_materiality"]["useful_fraction"] is not None
            and day["rankings"][baseline]["useful_fraction"] is not None
        ]
        differences[baseline] = {
            "paired_labeled_days": len(values),
            "mean_daily_usefulness_difference": mean(values) if values else None,
            "standard_error_across_days": stdev(values) / math.sqrt(len(values))
            if len(values) > 1
            else None,
        }
    return {"strategies": summaries, "recorded_vs_baseline": differences}


def blind_audit(result: dict[str, Any], *, seed: int = 0) -> tuple[list[dict], dict[str, str]]:
    shuffled = list(STRATEGIES)
    random.Random(seed).shuffle(shuffled)
    mapping = dict(zip(("A", "B", "C"), shuffled, strict=True))
    rows = []
    for day in result["days"]:
        if not day["comparable"]:
            continue
        for alias, strategy in mapping.items():
            for rank, item in enumerate(day["rankings"][strategy]["items"], 1):
                rows.append(
                    {
                        "cutoff": day["cutoff"],
                        "version": alias,
                        "rank": rank,
                        **{
                            k: item[k]
                            for k in ("issuer_id", "ticker", "industry", "event_keys", "evidence")
                        },
                    }
                )
    return rows, mapping


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--audit-key", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    result = replay(load_dataset(args.input))
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    audit, key = blind_audit(result, seed=args.seed)
    if args.audit:
        args.audit.write_text(json.dumps(audit, indent=2) + "\n")
    if args.audit_key:
        args.audit_key.write_text(json.dumps(key, indent=2) + "\n")


if __name__ == "__main__":
    main()
