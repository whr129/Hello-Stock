"""Replay paired Decisions receipts. This command never sends a request."""

import csv
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from importance_probe import POLICIES, alert_stress, score

REPORTS = Path(__file__).resolve().parents[2] / "reports/eval"
PROMPTS = ("v1", "v2", "v3", "v4")


def paired_rows(prompt: str = "v1", *, direct_results: bool = False) -> list[dict]:
    if prompt not in PROMPTS:
        raise ValueError("Unknown predicate version")
    with (REPORTS / "headline-importance-20261231.csv").open() as f:
        labels = list(csv.DictReader(f))
    score(labels)  # Check the original sampling design before joining the new results.
    with (REPORTS / "headline-importance-live-20261231.csv").open() as f:
        routing = list(csv.DictReader(f))
    with (REPORTS / "headline-importance-prompts-20261231.csv").open() as f:
        predictions = list(csv.DictReader(f))
    rows, receipts = [], {}
    for old, new, trial in zip(labels, routing, predictions, strict=True):
        if prompt != "v1":
            new.update({key: trial[f"{prompt}_{key}"] for key in ("p", "inputs", "ms")})
        request = new["request"]
        if new["p"]:
            receipt = float(new["p"]), int(new["inputs"]), int(new["ms"])
            if not 0 <= receipt[0] <= 1 or min(receipt[1:]) <= 0:
                raise ValueError("Invalid prediction")
            # Successful calls on these frozen runs were uncached at $0.10/M.
            charge = Decimal(receipt[1]) / 10**7
        else:
            charge = Decimal(trial[f"{prompt}_unscored_usd"])
            if not charge.is_finite() or charge <= 0:
                raise ValueError("Missing charge for an unusable decision")
            receipt = None, None, None
        if (
            old["id"] != new["id"]
            or old["id"] != trial["id"]
            or request != trial["request"]
            or new["after"] not in {"high", "review", "extra", "keep", "media", "copy"}
            or (request == old["id"] and request in receipts)
            or (request != old["id"] and receipts.get(request) != (receipt, charge))
        ):
            raise ValueError("Inconsistent paired receipt")
        receipts[request] = receipt, charge
        if direct_results and new["after"] == "review" and trial["reported_result"] == "1":
            new["after"] = "high"
        rows.append(old | new | dict(topic=trial["topic"], incident=trial["incident"], usd=charge))
    return rows


def compare(rows: list[dict], *, threshold: float = 0.5) -> dict:
    """Count opens by original blind ID and charges by unique request."""
    positive = {r["id"] for r in rows if r["a"] == r["b"] == "M"}
    missed = {r["id"] for r in rows if r["band"] == "keep"} & positive
    other_languages = {r["id"] for r in rows if r["multilingual_miss"] == "1"}
    if not other_languages <= missed:
        raise ValueError("Language tags must refer to audited misses")
    results = {}
    arms = [(version, policy) for version in ("before", "after") for policy in POLICIES]
    arms += [("wider_script_check", "tiered"), ("full_audit", "tiered")]
    for version, policy in arms:
        direct, review = POLICIES[policy]
        calls, selected = {}, set()
        reviewed = 0
        for row in rows:
            band = row["band" if version == "before" else "after"]
            if version != "before" and row["supplemental"] == "1":
                band = "review"
            if version == "wider_script_check" and band == "keep" and row["script"] == "1":
                band = "extra"
            if version == "full_audit":
                band = "review"
            if band in review:
                reviewed += 1
                calls[row["request"]] = row
                if row["p"] == "" or float(row["p"]) < threshold:
                    continue
            elif band not in direct:
                continue
            selected.add(row["id"])
        name = version if policy == "tiered" else f"{version}_{policy}"
        results[name] = dict(
            reviews=reviewed,
            calls=len(calls),
            unscored=sum(r["p"] == "" for r in calls.values()),
            tokens=sum(int(r["inputs"]) for r in calls.values() if r["inputs"]),
            usd=str(sum(r["usd"] for r in calls.values())),
            opens=len(selected),
            useful=len(positive & selected),
            missed=len(positive - selected),
            recovered=len(missed & selected),
            multilingual=len(other_languages & selected),
        )
    return results


def prompt_comparison() -> dict:
    """Hold the expanded routes and votes fixed across live questions."""
    results = {}
    for prompt in (*PROMPTS, "selected"):
        rows = (
            paired_rows("v3", direct_results=True) if prompt == "selected" else paired_rows(prompt)
        )
        outcomes = compare(rows)
        useful = [r for r in rows if r["a"] == r["b"] == "M"]
        reviewed = [r for r in useful if r["after"] in POLICIES["tiered"][1]]
        misses = {r["id"] for r in reviewed if r["p"] and float(r["p"]) < 0.5}
        abstentions = {r["id"] for r in reviewed if not r["p"]}
        original = {r["id"] for r in rows if r["topic"]}
        if prompt == "v1" and misses != original:
            raise ValueError("Expected one topic for every original model miss")
        reached = {r["id"] for r in reviewed} - misses - abstentions
        direct = {r["id"] for r in useful if r["after"] == "high"}
        selected = reached | direct
        incidents = {r["incident"] for r in useful if r["id"] in selected}
        if len(selected) != outcomes["after"]["useful"] or "" in incidents:
            raise ValueError("Inconsistent routes or missing incident labels")
        results[prompt] = dict(
            **outcomes["after"],
            audit_usd=outcomes["full_audit"]["usd"],
            audit_unscored=outcomes["full_audit"]["unscored"],
            model_misses=len(misses),
            rescued=len(original & selected),
            regressions=len((misses | abstentions) - original),
            incidents=len(incidents),
            by_topic=Counter(r["topic"] for r in useful if r["topic"] and r["id"] in selected),
        )
    return results


if __name__ == "__main__":
    rows = paired_rows()
    print(json.dumps(compare(rows), indent=2))
    print("Route changes", Counter((r["band"], r["after"]) for r in rows))
    for expanded in (False, True):
        print("Stress controls", json.dumps(alert_stress(expanded=expanded)))
    print("Prompt comparison", json.dumps(prompt_comparison(), indent=2))
