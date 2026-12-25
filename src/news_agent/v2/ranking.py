"""Deterministic selection shared by publication, Telegram and offline experiments."""

import math
from collections import defaultdict

REPORT_INDUSTRIES = 5
REPORT_COMPANIES = 2


def ndcg_at_two(relevance: list[bool], *, relevant_count: int) -> float | None:
    """Binary discounted gain relative to the best possible two distinct useful items."""
    if relevant_count == 0:
        return None
    discount = 1 / math.log2(3)
    gain = sum(
        weight * value for weight, value in zip((1.0, discount), relevance[:2], strict=False)
    )
    return gain / (1 + (discount if relevant_count > 1 else 0))


def priority(row: dict) -> tuple:
    """Score only eligible evidence. Break ties by qualified support, freshness and ID."""
    score = row["materiality"]
    return (
        not row.get("review_eligible", True),
        score is None,
        -(score or 0),
        -row["independent_sources"],
        -row["known_timestamp"],
        row["event_id"] if "event_id" in row else row["issuer_id"],
    )


def ranked_companies(
    members: list[dict], events: list[dict], *, checked_ids: set[str]
) -> list[dict]:
    """Keep unassessed observations visible without assigning a numeric materiality."""
    by_issuer = defaultdict(list)
    for event in events:
        if event["status"] != "active":
            continue
        for issuer_id in set(event["issuer_ids"]):
            eligible = event.get("review_eligible", True) and issuer_id in event.get(
                "eligible_issuer_ids", event["issuer_ids"]
            )
            by_issuer[issuer_id].append(
                event
                | {
                    "review_eligible": eligible,
                    "materiality": event["materiality"] if eligible else None,
                    "independent_sources": event.get("issuer_support", {}).get(
                        issuer_id, event["independent_sources"]
                    )
                    if eligible
                    else 0,
                }
            )
    companies = []
    for member in members:
        changes = sorted(by_issuer[member["issuer_id"]], key=priority)
        first = changes[0] if changes else {}
        companies.append(
            {
                **member,
                "checked": member["issuer_id"] in checked_ids
                and all(event["materiality"] is not None for event in changes),
                "materiality": first.get("materiality"),
                "event_ids": [event["event_id"] for event in changes],
                "independent_sources": first.get("independent_sources", 0),
                "known_timestamp": first.get("known_timestamp", 0),
                "review_eligible": first.get("review_eligible", False),
            }
        )
    return companies
