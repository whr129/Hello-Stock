"""Validate archived Dec 31 run receipts separately from the offline benchmark suite."""

import csv
from decimal import Decimal
from pathlib import Path

ARCHIVE = Path(__file__).resolve().parents[2] / "data/evaluations"


def frozen_live_receipts_reconcile_quality_and_cost():
    with (ARCHIVE / "article-events-20261231.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len({r["request_sha256"] for r in rows}) == 48
    assert sum(Decimal(r["usd"]) for r in rows) == Decimal("0.0070221")
    for mode, total in (("five", 19), ("full", 18)):
        batch = [r for r in rows if r["input"] == mode]
        assert len(batch) == len({r["id"] for r in batch}) == 24
        for r in batch:
            assert Decimal(r["usd"]) == Decimal(r["input_tokens"]) / 10**7
            pair = r["companies"] == r["gold_companies"] and r["action"] == r["gold_action"]
            for prefix in ("", "local_"):
                supported = pair and r[prefix + "paragraph"] in r["gold_paragraphs"].split("|")
                assert int(r[prefix + "matched"]) == int(supported)
        assert sum(int(r["matched"]) for r in batch) == 7
        assert sum(int(r["local_matched"]) for r in batch) == total
        assert sum(int(r["local_matched"]) for r in batch if r["id"].startswith("B")) == 4


def no_double_billing_or_partial_credit_in_frozen_results():
    def rows(name):
        with (ARCHIVE / f"{name}-20261231.csv").open() as stream:
            return list(csv.DictReader(stream))

    headlines = rows("headline-attribution")
    downloads = rows("publisher-downloads")
    events = rows("event-grounding")
    assert len(downloads) == len({r["host"] for r in downloads}) == 368
    assert {r["id"] for r in downloads} <= {
        r["id"] for r in headlines if r["before_selected"] == "1"
    }
    assert sum(r["status"] == "readable" for r in downloads) == 250
    assert sum(int(r["after_selected"]) for r in headlines) == 488
    assert sum(int(r["after_selected"]) * int(r["useful"]) for r in headlines) == 409
    calls = [r for r in events if r["source_call"] == "live"]
    assert len(calls) == len({r["request_sha256"] for r in calls}) == 274
    assert len({r["request_sha256"] for r in headlines if r["request_sha256"]}) == 963
    assert sum(Decimal(r["cost_usd"]) for r in calls + headlines) == Decimal("0.0814639")
    for r in events:
        match = r["names"] == r["gold_names"] and r["action"] == r["gold_action"]
        refs = (r["gold_singles"] + "|" + r["gold_pairs"]).split("|")
        assert int(r["linked_ok"]) == int(bool(match and r["cited"] and r["cited"] in refs))
    for version, total in (("old", 21), ("new", 36)):
        group = [r for r in events if r["variant"] == version and r["mode"] == "five"]
        assert len(group) == len({r["id"] for r in group}) == 64
        assert sum(int(r["linked_ok"]) for r in group) == total


if __name__ == "__main__":
    frozen_live_receipts_reconcile_quality_and_cost()
    no_double_billing_or_partial_credit_in_frozen_results()
    print("Archived article, headline and publisher receipts reconciled.")
