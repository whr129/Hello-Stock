"""Private offline alert-policy comparisons; never writes live configuration or sends."""

from __future__ import annotations

import argparse
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from news_agent.v2.replay import MAX_ROWS, load_dataset, number, timestamp


def feedback_summary(deliveries: list[dict], feedback: list[dict]) -> dict[str, Any]:
    permitted = {
        (d["delivery_id"], d["user_id"], d["chat_id"]): d
        for d in deliveries
        if d.get("confirmed") is True
    }
    latest = {}
    rejected = 0
    for row in feedback:
        identity = (row["delivery_id"], row["user_id"], row["chat_id"])
        delivery = permitted.get(identity)
        if (
            delivery is None
            or row.get("verified") is not True
            or row.get("label") not in {"useful", "already_knew", "irrelevant"}
            or timestamp(row["recorded_at"]) < timestamp(delivery["sent_at"])
        ):
            rejected += 1
            continue
        previous = latest.get(identity)
        if previous is None or timestamp(previous["recorded_at"]) < timestamp(row["recorded_at"]):
            latest[identity] = row
    counts = {
        label: sum(row["label"] == label for row in latest.values())
        for label in ("useful", "already_knew", "irrelevant")
    }
    return {
        "confirmed_deliveries": len(permitted),
        "responded": len(latest),
        "response_rate": len(latest) / len(permitted) if permitted else None,
        "useful_fraction_of_responses": counts["useful"] / len(latest) if latest else None,
        "counts": counts,
        "rejected_feedback": rejected,
    }


def compare_policies(data: dict[str, Any]) -> dict[str, Any]:
    fields = ("events", "feedback", "deliveries", "pilot_feedback", "pilot_deliveries")
    if any(not isinstance(data.get(f, []), list) for f in fields):
        raise ValueError("Shadow inputs must be arrays")
    if sum(len(data.get(f, [])) for f in fields) > MAX_ROWS:
        raise ValueError("Shadow export exceeds 50,000 records")
    policies = data.get("policies", {})
    if set(policies) != {"current", "proposed"}:
        raise ValueError("Provide explicit current and proposed policies")
    events = sorted(
        data.get("events", []),
        key=lambda e: (timestamp(e["decision_at"]), e["event_key"], e["revision"]),
    )
    keys = [(e["event_key"], e["revision"]) for e in events]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate event revisions")
    outcomes = {}
    for name, policy in policies.items():
        threshold = number(policy["materiality_threshold"], maximum=3)
        cooldown = timedelta(minutes=number(policy["cooldown_minutes"], maximum=10080))
        if type(policy.get("strict_sources")) is not bool:
            raise ValueError("strict_sources must be explicit")
        sent, selected, decisions = {}, set(), []
        for event in events:
            known = timestamp(event["decision_at"])
            if timestamp(event["known_at"]) > known:
                raise ValueError("Decision cannot precede event knowledge")
            score = event.get("materiality")
            if score is not None:
                number(score, maximum=3)
            reason = "would_alert"
            if event.get("public") is not True or event.get("historical_partial"):
                reason = "untrusted_history"
            elif event.get("status") != "active":
                reason = "inactive_revision"
            elif policy["strict_sources"] and event.get("review_eligible") is not True:
                reason = "source_not_eligible"
            elif score is None or score < threshold:
                reason = "unscored_or_below_threshold"
            elif timestamp(event["assessed_at"]) > known:
                reason = "assessment_not_yet_available"
            elif event["event_key"] in selected:
                reason = "event_already_selected"
            elif any(
                known - sent[issuer] < cooldown for issuer in event["issuer_ids"] if issuer in sent
            ):
                reason = "issuer_cooldown"
            if reason == "would_alert":
                selected.add(event["event_key"])
                sent.update({issuer: known for issuer in event["issuer_ids"]})
            decisions.append(
                {"event_key": event["event_key"], "revision": event["revision"], "reason": reason}
            )
        labeled = {e["event_key"]: e for e in events if type(e.get("critical")) is bool}
        critical = {key for key, e in labeled.items() if e["critical"]}
        selected_labels = {
            e["event_key"]: e
            for e in events
            if e["event_key"] in selected and type(e.get("useful")) is bool
        }
        useful = [e["useful"] for e in selected_labels.values()]
        outside = {key for key in critical if labeled[key].get("outside_universe") is True}
        thin = {
            key: event
            for key, event in selected_labels.items()
            if event.get("thin_industry") is True
        }
        outcomes[name] = {
            "would_alert_count": len(selected),
            "decisions": decisions,
            "critical_misses": sorted(critical - selected) if labeled else None,
            "critical_outside_misses": sorted(outside - selected) if outside else None,
            "thin_industry_irrelevant": sorted(
                key for key, event in thin.items() if not event["useful"]
            )
            if thin
            else None,
            "labeled_useful_fraction": sum(useful) / len(useful) if useful else None,
        }
    return {
        "offline": True,
        "promotion_allowed": False,
        "policies": outcomes,
        "pilot": feedback_summary(data.get("pilot_deliveries", []), data.get("pilot_feedback", [])),
        "post_launch": feedback_summary(data.get("deliveries", []), data.get("feedback", [])),
        "limitations": [
            "No live rules, budgets, delivery or recursive tuning are modified.",
            "Feedback fractions describe respondents; silence is not negative feedback.",
            "Pilot comparisons are observational and require comparable audience and coverage.",
            "Correction notifications need a separate delivery policy; an event is selected once.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(compare_policies(load_dataset(args.input)), indent=2) + "\n")


if __name__ == "__main__":
    main()
