"""Offline duplicate-suppression experiment. Outputs JSON and never changes production policy.

Run with PYTHONPATH=src .venv/bin/python scripts/benchmark_story_dedupe.py.
Cached MiniLM cosine scores let the benchmark run without a model or network.
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from news_agent.alerts.evidence import ArticleEvidence, event_identity, latest_evidence, same_event
from news_agent.ingestion.dedupe import exact_content_key

DEFAULT_CASES = Path(__file__).resolve().parents[1] / "tests/evaluation/story_dedupe.json"
NOW = datetime(2026, 1, 5, 15, tzinfo=UTC)
STOP = set("a an the its has have had at by from in of on per that to will with and".split())
ALIASES = {
    **dict.fromkeys(
        "cuts cut lowers lower reduces reduce decreased fell drops".split(), "decrease"
    ),
    **dict.fromkeys(
        "raises raise increases increased rose lifts higher growth".split(), "increase"
    ),
    **dict.fromkeys("forecast guidance outlook".split(), "outlook"),
    **dict.fromkeys("profit earnings".split(), "profit"),
    **dict.fromkeys("revenue sales".split(), "revenue"),
    **dict.fromkeys("acquires acquire buys buy".split(), "acquire"),
    **dict.fromkeys("closes close shut shuts closed".split(), "close"),
    **dict.fromkeys("factory plant".split(), "plant"),
    **dict.fromkeys("cutting eliminating eliminate".split(), "decrease"),
    **dict.fromkeys("jobs positions workforce".split(), "jobs"),
    **dict.fromkeys("stock shares share".split(), "share"),
    **dict.fromkeys("repurchase buyback".split(), "buyback"),
    **dict.fromkeys("approved authorized".split(), "approved"),
    **dict.fromkeys("contract agreement".split(), "contract"),
    **dict.fromkeys("reports reported posts".split(), "reports"),
}


def tokens(item: dict) -> set[str]:
    words = re.findall(r"[a-z]+|\d+(?:\.\d+)?", (item["title"] + " " + item["text"]).lower())
    return {ALIASES.get(word, word) for word in words if word not in STOP}


def similarity(case: dict) -> float:
    left, right = tokens(case["left"]), tokens(case["right"])
    return len(left & right) / max(1, len(left | right))


def compatible(case: dict) -> bool:
    left, right = case["left"], case["right"]
    if not left["text"].strip() or not right["text"].strip():
        return False
    if not left["tickers"] or set(left["tickers"]) != set(right["tickers"]):
        return False
    if abs(case["hours_apart"]) > 36:
        return False
    if left.get("fiscal_period") != right.get("fiscal_period"):
        return False
    a, b = tokens(left), tokens(right)
    # Claim direction and units are separate from general word overlap.
    for markers in (
        {"increase", "decrease"},
        {"not", "no", "never"},
        {"million", "billion", "thousand"},
    ):
        if a & markers != b & markers:
            return False
    return {word for word in a if word[0].isdigit()} == {word for word in b if word[0].isdigit()}


def exact(case: dict) -> bool:
    left, right = case["left"], case["right"]
    key = exact_content_key(left["title"], left["text"])
    return key is not None and key == exact_content_key(right["title"], right["text"])


def articles(case: dict, *, same_publisher: bool = False) -> list[ArticleEvidence]:
    evidence = []
    for index, item in enumerate((case["left"], case["right"])):
        stamp = NOW + timedelta(hours=index * case["hours_apart"])
        evidence.append(
            ArticleEvidence(
                article_id=str(index),
                url=f"https://p{0 if same_publisher else index}.example/{case['id']}/{index}",
                title=item["title"],
                text=item["text"],
                tickers=item["tickers"],
                published_at=stamp,
                first_seen_at=stamp,
                provider_metadata={"fiscal_period": item["fiscal_period"]}
                if item.get("fiscal_period")
                else {},
            )
        )
    return evidence


def grouped(case: dict) -> bool:
    return same_event(*(event_identity(item) for item in articles(case)))


def guarded_rewrite(case: dict) -> bool:
    # Simulate one publisher. Hold the guarded exact-copy baseline constant.
    if exact(case):
        return compatible(case)
    return len(latest_evidence(articles(case, same_publisher=True))) == 1


def metrics(cases: list[dict], predict) -> dict:
    counts = Counter({key: 0 for key in ("tp", "fp", "tn", "fn")})
    errors = []
    for case in cases:
        actual = bool(predict(case))
        truth = case["duplicate"]
        counts[("t" if actual == truth else "f") + ("p" if actual else "n")] += 1
        if actual != truth:
            errors.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "error": "false_merge" if actual else "missed_duplicate",
                }
            )
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    assert sum(counts.values()) == len(cases)
    return dict(counts) | {
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "f1": round(2 * tp / (2 * tp + fp + fn), 4) if 2 * tp + fp + fn else None,
        "errors": errors,
    }


def calibrate(cases: list[dict], score, grid: tuple[float, ...]) -> dict:
    sweep = []
    for threshold in grid:
        result = metrics(cases, lambda case, t=threshold: compatible(case) and score(case) >= t)
        sweep.append({"threshold": threshold, **{k: v for k, v in result.items() if k != "errors"}})
    safe = [row for row in sweep if row["fp"] == 0 and row["tp"] > 0]
    chosen = max(safe, key=lambda row: (row["tp"], row["threshold"])) if safe else None
    return {"threshold": chosen["threshold"] if chosen else None, "sweep": sweep}


def benchmark(path: Path) -> dict:
    dataset = json.loads(path.read_text())
    cases = dataset["cases"]
    assert len({case["id"] for case in cases}) == len(cases)
    assert all(type(case["duplicate"]) is bool for case in cases)
    assert all(case["split"] in {"calibration", "holdout"} for case in cases)
    groups = {
        split: [case for case in cases if case["split"] == split]
        for split in ("calibration", "holdout")
    }
    assert all({case["duplicate"] for case in rows} == {False, True} for rows in groups.values())
    lines = [c[k]["title"] + "\n" + c[k]["text"] for c in cases for k in ("left", "right")]
    digest = hashlib.sha256(json.dumps(lines, ensure_ascii=False).encode()).hexdigest()
    assert dataset["embedding"]["rows_sha256"] == digest, "Recompute cached cosine scores"
    assert all(-1 <= case["cosine"] <= 1 for case in cases)
    methods = {
        "exact_content_key": exact,
        "guarded_exact": lambda case: compatible(case) and exact(case),
        "same_publisher_rewrite": guarded_rewrite,
        "current_event_grouping": grouped,
        "normalized_jaccard_0.8": lambda case: similarity(case) >= 0.8,
        "minilm_0.8": lambda case: case["cosine"] >= 0.8,
        "minilm_0.9": lambda case: case["cosine"] >= 0.9,
    }
    calibration = {}
    for name, score, grid in (
        ("jaccard", similarity, (0.4, 0.5, 0.6, 0.7, 0.8, 0.9)),
        ("minilm", lambda case: case["cosine"], (0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.98)),
    ):
        calibration[name] = calibrate(groups["calibration"], score, grid)
        t = calibration[name]["threshold"]
        if t is not None:
            methods["guarded_" + name] = lambda case, f=score, t=t: (
                compatible(case) and f(case) >= t
            )
    return {
        "provenance": dataset["provenance"],
        "definition": dataset["definition"],
        "counts": {
            split: dict(Counter("duplicate" if row["duplicate"] else "distinct" for row in rows))
            for split, rows in groups.items()
        },
        "selection": "Maximum calibration true positives with zero false merges; higher "
        "threshold breaks ties. Holdout does not select thresholds.",
        "calibration": calibration,
        "embedding": dataset["embedding"],
        "results": {
            split: {name: metrics(rows, method) for name, method in methods.items()}
            for split, rows in groups.items()
        },
        "limits": [
            "Synthetic small corpus; no production quality or cost claim.",
            "Synonym vocabulary and cases share an author; calibration can be optimistic.",
            "Event grouping preserves revisions and is not a duplicate suppression rule.",
            "Bag-of-words similarity loses actor roles and number-to-metric assignments.",
            "MiniLM scores are frozen. Live alerts do not use this evaluation model.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    print(json.dumps(benchmark(parser.parse_args().cases), indent=2))
