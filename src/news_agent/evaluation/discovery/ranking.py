"""Score paired ranking traces without running models or tools."""

import random
from collections import defaultdict
from statistics import mean
from typing import Literal

from pydantic import model_validator

from news_agent.v2.ranking import ndcg_at_two

from . import Record


class Labels(Record):
    block_id: str
    eligible: dict[str, bool]
    expected_corrections: list[str]
    k: Literal[2, 5]

    @model_validator(mode="after")
    def check_labels(self):
        if not self.block_id or any(not key for key in self.eligible):
            raise ValueError("Labels require nonempty block and case identifiers")
        if len(set(self.expected_corrections)) != len(self.expected_corrections):
            raise ValueError("Correction labels must be unique")
        return self


class Observation(Record):
    shortlist: list[str]
    b: list[str]
    c: list[str]
    c_mode: Literal["model", "fallback", "failure"]
    b_corrections: list[str]
    c_corrections: list[str]


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _average(values: list[float]) -> float | None:
    return mean(values) if values else None


def score(cases: list[tuple[dict, dict]]) -> dict[str, int | float | None]:
    """The caller separates daily and weekly cases and provides blinded labels."""
    rows = [(Labels.model_validate(a), Observation.model_validate(b)) for a, b in cases]
    if len({label.k for label, _ in rows}) > 1:
        raise ValueError("Score daily and weekly cases separately")
    counts = defaultdict(int)
    quality: dict[str, list[float]] = defaultdict(list)
    deltas: dict[str, list[float]] = defaultdict(list)
    for label, observed in rows:
        counts["cases"] += 1
        counts["eligible_cases"] += bool(label.eligible)
        relevant = {key for key, useful in label.eligible.items() if useful}
        counts["useful_census_items"] += len(relevant)
        shortlist = observed.shortlist
        shortlist_valid = (
            len(shortlist) <= 10
            and len(shortlist) == len(set(shortlist))
            and set(shortlist) <= label.eligible.keys()
        )
        counts["invalid_shortlists"] += not shortlist_valid
        counts["retrieved_useful_items"] += (
            len(relevant.intersection(shortlist)) if shortlist_valid else 0
        )
        counts[f"c_{observed.c_mode}_cases"] += 1
        counts["expected_corrections"] += len(label.expected_corrections)
        pair: dict[str, float | None] = {}
        baseline_valid = False
        for arm, selected, corrections in (
            ("b", observed.b, observed.b_corrections),
            ("c", observed.c, observed.c_corrections),
        ):
            valid = (
                shortlist_valid
                and len(selected) <= label.k
                and len(selected) == len(set(selected))
                and len(corrections) == len(set(corrections))
                and set(selected) <= set(shortlist)
            )
            if arm == "b":
                valid = valid and selected == shortlist[: label.k]
                baseline_valid = valid
            elif observed.c_mode == "fallback":
                valid = (
                    valid
                    and selected == observed.b == shortlist[: label.k]
                    and corrections == observed.b_corrections
                )
            elif observed.c_mode == "failure":
                valid = False
            counts[f"{arm}_invalid_cases"] += not valid
            useful = len(relevant.intersection(selected)) if valid else 0
            counts[f"{arm}_useful_items"] += useful
            counts[f"{arm}_returned_slots"] += len(selected)
            counts[f"{arm}_available_slots"] += label.k
            counts[f"{arm}_unfilled_slots"] += max(0, label.k - len(selected))
            counts[f"{arm}_abstentions"] += valid and not selected
            counts[f"{arm}_correct_abstentions"] += valid and not selected and not relevant
            counts[f"{arm}_corrections_recovered"] += len(
                set(corrections).intersection(label.expected_corrections)
            )
            counts[f"{arm}_unsupported_corrections"] += len(
                set(corrections).difference(label.expected_corrections)
            )
            if label.k == 2:
                value = ndcg_at_two(
                    [key in relevant for key in selected] if valid else [],
                    relevant_count=len(relevant),
                )
            else:
                value = useful / label.k if label.eligible else None
            pair[arm] = value
            if value is not None:
                quality[arm].append(value)
            if arm == "c" and observed.c_mode == "model":
                counts["c_model_useful_items"] += useful
                counts["c_model_available_slots"] += label.k
                counts["c_model_returned_slots"] += len(selected)
                if value is not None:
                    quality["c_model"].append(value)
        if (
            observed.c_mode == "model"
            and baseline_valid
            and pair["c"] is not None
            and pair["b"] is not None
        ):
            deltas[label.block_id].append(pair["c"] - pair["b"])

    result: dict[str, int | float | None] = dict(counts)
    for name in (
        "cases",
        "eligible_cases",
        "invalid_shortlists",
        "useful_census_items",
        "retrieved_useful_items",
        "expected_corrections",
        "c_model_cases",
        "c_fallback_cases",
        "c_failure_cases",
    ):
        result[name] = counts[name]
    result["shortlist_useful_recall_at_10"] = _ratio(
        counts["retrieved_useful_items"], counts["useful_census_items"]
    )
    metric = "ndcg_at_2" if rows and rows[0][0].k == 2 else "useful_share_at_5"
    for arm in ("b", "c", "c_model"):
        result[f"{arm}_{metric}"] = _average(quality[arm])
        result[f"{arm}_quality_cases"] = len(quality[arm])
        result[f"{arm}_useful_slot_efficiency"] = _ratio(
            counts[f"{arm}_useful_items"], counts[f"{arm}_available_slots"]
        )
        result[f"{arm}_useful_returned_share"] = _ratio(
            counts[f"{arm}_useful_items"], counts[f"{arm}_returned_slots"]
        )
    for arm in ("b", "c"):
        result[f"{arm}_correction_recall"] = _ratio(
            counts[f"{arm}_corrections_recovered"], counts["expected_corrections"]
        )
    blocks = [mean(values) for _, values in sorted(deltas.items())]
    result["paired_model_cases"] = sum(len(values) for values in deltas.values())
    result["paired_blocks"] = len(blocks)
    result["paired_block_delta"] = _average(blocks)
    result["paired_delta_ci95_low"] = None
    result["paired_delta_ci95_high"] = None
    if len(blocks) >= 10:
        rng = random.Random(0)
        samples = sorted(mean(rng.choices(blocks, k=len(blocks))) for _ in range(2000))
        result["paired_delta_ci95_low"] = samples[49]
        result["paired_delta_ci95_high"] = samples[1949]
    return result
