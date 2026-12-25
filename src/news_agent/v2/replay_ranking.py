"""Select company slots without labels, then grade just the attributed revisions."""

from collections import defaultdict
from datetime import datetime
from statistics import mean

from news_agent.v2.ranking import REPORT_INDUSTRIES, ndcg_at_two, priority, ranked_companies


def select_slots(
    strategy: str,
    members: dict,
    changes: list[dict],
    assessed: dict,
    attention: dict,
    snapshot: dict | None,
    top_k: int,
) -> tuple[list[dict], dict[str, dict[str, set[str]]]]:
    """Compare within the same industries. Paid strategies abstain on missing scores."""
    candidates = defaultdict(lambda: defaultdict(set))
    prepared = []
    for index, event in enumerate(sorted(changes, key=lambda e: e["event_key"]), 1):
        if event["status"] != "active":
            continue
        key = event["event_key"]
        eligible = event["issuer_ids"] if event.get("review_eligible") is True else []
        eligible = set(eligible).intersection(event.get("eligible_issuer_ids", eligible), members)
        if strategy == "published":
            eligible = set(event["issuer_ids"]).intersection(members)
        for issuer in eligible:
            candidates[members[issuer]["industry"]][issuer].add(key)
        record = assessed.get((key, event["revision"]), {})
        value = None
        if strategy == "recorded_materiality":
            value = record.get("materiality")
        elif strategy == "upper_probability":
            probabilities = record.get("probabilities")
            if probabilities:
                value = sum(probabilities[2:])
        if strategy in ("recorded_materiality", "upper_probability") and value is None:
            continue
        prepared.append(
            event
            | {
                "event_id": event.get("event_id") or -index,
                "issuer_ids": sorted(eligible),
                "materiality": value,
                "known_timestamp": datetime.fromisoformat(event["known_at"]).timestamp(),
                "independent_sources": event.get("independent_sources", 0),
            }
        )

    by_id = {event["event_id"]: event for event in prepared}
    groups = defaultdict(list)
    display = (snapshot or {}).get("display", [])
    sectors = list(dict.fromkeys(item["industry"] for item in display))
    if strategy == "published":
        for slot in display:
            event = by_id.get(slot["event_id"])
            issuer = slot["issuer_id"]
            if event and issuer in members and issuer in event["issuer_ids"]:
                groups[members[issuer]["industry"]].append((issuer, event, None))
    else:
        companies = ranked_companies(list(members.values()), prepared, checked_ids=set())
        for company in companies:
            if not company["event_ids"]:
                continue
            if strategy == "attention":
                company["materiality"] = attention.get(company["issuer_id"], {}).get("score")
            elif strategy == "distinct_events":
                company["materiality"] = len(company["event_ids"])
            elif strategy == "evidence":
                company["materiality"] = company["independent_sources"]
        for company in sorted(companies, key=priority):
            if company["materiality"] is not None and company["event_ids"]:
                event = by_id[company["event_ids"][0]]
                groups[company["industry"]].append(
                    (company["issuer_id"], event, company["materiality"])
                )
    selected = []
    for industry in (sectors or sorted(groups))[:REPORT_INDUSTRIES]:
        for rank, (issuer, event, score) in enumerate(groups[industry][:top_k], 1):
            selected.append(
                {
                    "issuer_id": issuer,
                    "ticker": members[issuer].get("ticker", issuer),
                    "industry": industry,
                    "rank": rank,
                    "score": score,
                    "event_keys": [event["event_key"]],
                    "revision": event["revision"],
                    "evidence": event.get("evidence", [])[:3],
                }
            )
    return selected, candidates


def grade_slots(selected: list[dict], labels: dict, candidates: dict, *, complete: bool) -> dict:
    """A second mention consumes a slot but gets no second usefulness credit."""
    seen = set()
    useful = []
    groups = defaultdict(list)
    for item in selected:
        key = item["event_keys"][0]
        value = labels.get(key, {}).get("useful")
        if value is not None:
            value = value and key not in seen
            useful.append(value)
        groups[item["industry"]].append(value)
        seen.add(key)

    first, second, gains = [], [], []
    for industry, values in groups.items():
        if values[0] is not None:
            first.append(values[0])
        if len(values) >= 2 and None not in values[:2]:
            second.append(mean(values[:2]))
        contest = candidates[industry]
        pool = set().union(*contest.values())
        if (
            len(contest) < 2
            or len(values) < 2
            or None in values[:2]
            or any("useful" not in labels.get(key, {}) for key in pool)
        ):
            continue
        relevant = {key for key in pool if labels[key]["useful"]}
        # At most one useful event per issuer and one credit per distinct event.
        ideal = min(len(relevant), sum(bool(keys & relevant) for keys in contest.values()))
        gain = ndcg_at_two(values, relevant_count=ideal)
        if gain is not None:
            gains.append(gain)
    critical = {key for key, label in labels.items() if label.get("critical")}
    misses = sorted(critical - seen)
    reviewed = any("critical" in label for label in labels.values())
    return {
        "items": selected,
        "labeled_items": len(useful),
        "useful_items": sum(useful),
        "useful_fraction": mean(useful) if useful and len(useful) == len(selected) else None,
        "precision_at_1": mean(first) if first and len(first) == len(groups) else None,
        "precision_at_2": mean(second) if second else None,
        "full_pairs": len(second),
        "ndcg_at_2": mean(gains) if gains else None,
        "ndcg_industries": len(gains),
        "competing_industries": sum(len(group) >= 2 for group in candidates.values()),
        "critical_misses": misses if complete else None,
        "observed_critical_misses": misses if reviewed else None,
        "misses_by_industry": {
            industry: sum(labels[k].get("industry", "unknown") == industry for k in misses)
            for industry in sorted({labels[k].get("industry", "unknown") for k in misses})
        },
        "duplicate_event_fraction": 1 - len(seen) / len(selected) if selected else None,
    }
