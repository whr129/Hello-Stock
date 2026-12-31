"""Replay paired Decisions receipts. This command never sends a request."""

import csv
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from importance_probe import POLICIES, alert_stress, score

REPORTS = Path(__file__).resolve().parents[2] / "reports/eval"


def paired_rows() -> list[dict]:
    with (REPORTS / "headline-importance-20261231.csv").open() as f:
        labels = list(csv.DictReader(f))
    score(labels)  # Check the original sampling design before joining the new results.
    rows, receipts = [], {}
    with (REPORTS / "headline-importance-live-20261231.csv").open() as f:
        for old, new in zip(labels, csv.DictReader(f), strict=True):
            request = new["request"]
            receipt = float(new["p"]), int(new["inputs"]), int(new["ms"])
            if (
                old["id"] != new["id"]
                or new["after"] not in {"high", "review", "extra", "keep", "media", "copy"}
                or not 0 <= receipt[0] <= 1
                or min(receipt[1:]) <= 0
                or (request == old["id"] and request in receipts)
                or (request != old["id"] and receipts.get(request) != receipt)
            ):
                raise ValueError("Inconsistent paired receipt")
            receipts[request] = receipt
            rows.append(old | new)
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
                calls[row["request"]] = int(row["inputs"])
                if float(row["p"]) < threshold:
                    continue
            elif band not in direct:
                continue
            selected.add(row["id"])
        # All receipts in this frozen run were uncached at $0.10/M.
        name = version if policy == "tiered" else f"{version}_{policy}"
        results[name] = dict(
            reviews=reviewed,
            calls=len(calls),
            tokens=sum(calls.values()),
            usd=str(Decimal(sum(calls.values())) / 10**7),
            opens=len(selected),
            useful=len(positive & selected),
            missed=len(positive - selected),
            recovered=len(missed & selected),
            multilingual=len(other_languages & selected),
        )
    return results


if __name__ == "__main__":
    rows = paired_rows()
    print(json.dumps(compare(rows), indent=2))
    print("Route changes", Counter((r["band"], r["after"]) for r in rows))
    for expanded in (False, True):
        print("Stress controls", json.dumps(alert_stress(expanded=expanded)))
