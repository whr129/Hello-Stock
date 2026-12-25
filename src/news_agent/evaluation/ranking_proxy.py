"""Offline ranking diagnostic using only the two committed synthetic Jev alert archives."""

import argparse
import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby
from pathlib import Path
from statistics import mean

from news_agent.alerts.decision import JevDecision, JevError, _parse_decision
from news_agent.alerts.evidence import ArticleEvidence
from news_agent.alerts.service import assessment_state, build_evidence_state
from news_agent.evaluation.alerts import ROOT, AlertCase
from news_agent.v2.ranking import ndcg_at_two

SPLITS = {
    "development": ("market_alert_cases.jsonl", "20261031T033759518276Z", 36),
    "holdout": ("market_alert_holdout_cases.jsonl", "20261105T235809369120Z", 24),
}
MODEL = "typesafe/jev-1.14-20261014"
PROMPT = "market-alert-v2"
GROUP_SIZE = 6
EARNINGS_TITLE = re.compile(r"\b(?:earnings|quarterly results)\b", re.IGNORECASE)
STRATEGIES = ("primary_source", "earnings_title", "expected_level", "p2_plus_p3")


@dataclass(frozen=True)
class Slot:
    case_id: str
    digest: str
    scores: dict[str, float]
    useful: bool
    urgent: bool


def _slot(case: AlertCase, row: dict) -> Slot:
    if (
        row.get("error")
        or row.get("provider", "jev") != "jev"
        or row.get("category") != case.category
        or row.get("expected_delivery") != case.expected_delivery
        or row.get("expected_sentiments") != case.expected_sentiments
    ):
        raise ValueError(f"Failed result or label mismatch for {case.id}")
    evidence = [ArticleEvidence.model_validate(e) for e in case.state["evidence"]]
    if len(evidence) != 1 or evidence[0].source_id != "synthetic.example":
        raise ValueError(f"Expected one synthetic evidence item for {case.id}")
    state = assessment_state(
        build_evidence_state(evidence, windows=case.state.get("sentiment_windows")),
        as_of=datetime.fromisoformat(case.state["as_of"]),
        event_revision=case.state["event_revision"],
        delivery_history=case.state["delivery_history"],
    )
    digest = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    if digest != row.get("input_digest"):
        raise ValueError(f"Input digest mismatch for {case.id}")

    decision = JevDecision.model_validate(row.get("decision"))
    if (
        decision.provider != "jev"
        or decision.model != MODEL
        or row["decision"].get("prompt_version") != PROMPT
    ):
        raise ValueError(f"Unexpected provider, model or prompt for {case.id}")
    # Validate the saved raw response with the same parser used at collection time.
    try:
        parsed = _parse_decision(
            row.get("provider_response"), case.tickers, MODEL, decision.attempts
        )
    except JevError as exc:
        raise ValueError(f"Invalid archived response for {case.id}") from exc
    if parsed != decision:
        raise ValueError(f"Archived response and decision disagree for {case.id}")
    p = decision.probabilities["materiality"]
    if not math.isclose(sum(p.values()), 1, abs_tol=1e-9):
        raise ValueError(f"Incomplete probability mass for {case.id}")
    # Provider scores and probabilities were rounded independently. Use the
    # same distribution for both rankings and keep equal decimal sums tied.
    scores = {
        "primary_source": int(evidence[0].primary_source),
        "earnings_title": int(bool(EARNINGS_TITLE.search(evidence[0].title))),
        "expected_level": round(p["1"] + 2 * p["2"] + 3 * p["3"], 10),
        "p2_plus_p3": round(p["2"] + p["3"], 10),
    }
    return Slot(
        case_id=case.id,
        digest=hashlib.sha256(case.id.encode()).hexdigest(),
        scores=scores,
        useful=case.expected_delivery in {"daily_report", "immediate_alert"},
        urgent=case.expected_delivery == "immediate_alert",
    )


def load_slots(cases: Path, archive: Path, expected_count: int) -> list[Slot]:
    fixtures = [
        AlertCase.model_validate_json(line, strict=True)
        for line in cases.read_text().splitlines()
        if line.strip()
    ]
    rows = [json.loads(line) for line in archive.read_text().splitlines() if line.strip()]
    by_id = {row["id"]: row for row in rows}
    if (
        len(rows) != expected_count
        or len(fixtures) != expected_count
        or len(by_id) != expected_count
        or set(by_id) != {case.id for case in fixtures}
    ):
        raise ValueError("Expected complete archives with matching, unique case IDs")
    return [_slot(case, by_id[case.id]) for case in fixtures]


def sensitivity(slots: list[Slot], strategy: str) -> float:
    """Exact mean P@2 over all six-case subsets, averaging ties uniformly."""
    ordered = sorted(slots, key=lambda s: s.scores[strategy], reverse=True)
    n = len(ordered)
    if n < GROUP_SIZE:
        raise ValueError("Need six cases for sensitivity")
    higher = 0
    useful_slots = 0.0
    for _, tied in groupby(ordered, key=lambda s: s.scores[strategy]):
        group = list(tied)
        # A rank is selected whenever zero or one higher-ranked cases join it.
        # Every permutation within a tie has the same expected useful fraction.
        for rank in range(higher, higher + len(group)):
            lower = n - 1 - rank
            selections = math.comb(lower, 5) + rank * math.comb(lower, 4)
            useful_slots += selections * sum(s.useful for s in group) / len(group)
        higher += len(group)
    return useful_slots / (2 * math.comb(n, GROUP_SIZE))


def _metrics(groups: list[list[Slot]], strategy: str) -> dict:
    hits_one = hits_two = caught = 0
    misses = []
    gains = []
    for group in groups:
        ranked = sorted(group, key=lambda slot: (-slot.scores[strategy], slot.digest))
        relevance = [slot.useful for slot in ranked[:2]]
        hits_one += relevance[0]
        hits_two += sum(relevance)
        caught += sum(slot.urgent for slot in ranked[:2])
        misses.extend(slot.case_id for slot in ranked[2:] if slot.urgent)
        gain = ndcg_at_two(relevance, relevant_count=sum(slot.useful for slot in group))
        if gain is not None:
            gains.append(gain)
    return {
        "all_subsets_precision_at_2": sensitivity([s for g in groups for s in g], strategy),
        "precision_at_1": hits_one / len(groups),
        "precision_at_2": hits_two / (2 * len(groups)),
        "ndcg_at_2": mean(gains) if gains else None,
        "urgent_caught_at_2": caught,
        "urgent_misses_at_2": len(misses),
        "missed_urgent_ids": sorted(misses),
    }


def summarize(slots: list[Slot]) -> dict:
    if not slots or len(slots) % GROUP_SIZE:
        raise ValueError("Expected complete groups of six cases")
    ordered = sorted(slots, key=lambda slot: slot.digest)
    groups = [ordered[i : i + GROUP_SIZE] for i in range(0, len(ordered), GROUP_SIZE)]
    return {
        "cases": len(slots),
        "groups": len(groups),
        "six_case_subsets": math.comb(len(slots), GROUP_SIZE),
        "useful": sum(slot.useful for slot in slots),
        "urgent": sum(slot.urgent for slot in slots),
        "ndcg_groups": sum(any(slot.useful for slot in group) for group in groups),
        "max_urgent_caught_at_2": sum(min(2, sum(s.urgent for s in g)) for g in groups),
        "primary_source_cases": sum(slot.scores["primary_source"] for slot in slots),
        "earnings_title_cases": sum(slot.scores["earnings_title"] for slot in slots),
        "strategies": {name: _metrics(groups, name) for name in STRATEGIES},
    }


def benchmark(root: Path = ROOT) -> dict:
    splits = {}
    seen: set[str] = set()
    for name, (filename, stamp, count) in SPLITS.items():
        cases = root / "tests/evaluation" / filename
        archive = root / "reports/eval" / f"market_alert_eval_{stamp}.jsonl"
        slots = load_slots(cases, archive, count)
        ids = {slot.case_id for slot in slots}
        if ids & seen:
            raise ValueError("Evaluation case IDs overlap across splits")
        seen.update(ids)
        splits[name] = summarize(slots) | {
            "cases_sha256": hashlib.sha256(cases.read_bytes()).hexdigest(),
            "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        }
    return {
        "offline": True,
        "model": MODEL,
        "prompt_version": PROMPT,
        "group_size": GROUP_SIZE,
        "grouping_and_ties": "Ascending SHA-256 of case ID within each split",
        "useful_labels": ["daily_report", "immediate_alert"],
        "urgent_label": "immediate_alert",
        "limitations": (
            "Synthetic alert routing labels serve as a proxy. Each case occupies one slot. "
            "This diagnostic does not measure human usefulness or the research model."
        ),
        "splits": splits,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        print(json.dumps(benchmark(), indent=2, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.exit(2, f"Cannot validate the archived benchmark inputs ({type(exc).__name__})\n")


if __name__ == "__main__":
    main()
