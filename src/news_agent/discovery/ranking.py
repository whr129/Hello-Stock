"""Deterministic discovery ranking over currently permitted records at one pin."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from math import isfinite
from typing import Any

VERSION = "discovery-b-v1"
# Each alternative promotes exactly one key, preserving the target's default order.
_POLICIES = {
    "industries": ("breadth", ("breadth", "materiality"), {"materiality"}),
    "themes": (
        "momentum",
        (
            "material_change",
            "progressions",
            "independent_issuers",
            "absolute_weekly_change",
            "active_weeks",
            "recency",
        ),
        {"breadth", "novelty"},
    ),
    "companies": (
        "research_priority",
        ("scale", "developments", "disclosed", "recency"),
        {"materiality", "novelty"},
    ),
    "events": ("materiality", ("materiality", "origins", "recency"), {"novelty"}),
}


def _metric(row: Mapping[str, Any], field: str, target: str) -> int | float | None:
    if field == "absolute_weekly_change":
        change = row.get("weekly_change")
        return abs(change) if type(change) is int and row.get("comparable", True) else None
    if field == "breadth":
        if target == "themes":
            return _metric(row, "independent_issuers", target)
        checked = row.get("checked")
        material = row.get("material")
        if (
            row.get("complete") is True
            and type(checked) is int
            and checked >= 5
            and type(material) is int
            and 0 <= material <= checked
        ):
            return material / checked
        return None
    value = row.get(field)
    if value is None:
        return None
    if field == "scale":
        return {"comparable": 2, "commitment": 1}.get(value)
    if field == "novelty":
        return {"first": 2, "changed": 1, "unchanged": 0}.get(value)
    if field == "recency":
        moment = datetime.fromisoformat(value) if isinstance(value, str) else value
        if not isinstance(moment, datetime) or moment.utcoffset() is None:
            raise ValueError("recency needs an aware instant")
        return moment.timestamp()
    if field in {"material_change", "disclosed"}:
        return int(value) if isinstance(value, bool) else None
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError(f"invalid ranking metric {field}")
    return value


def rank_research(
    items: Sequence[Mapping[str, Any]],
    target: str,
    rank_by: str | None = None,
    *,
    baseline: str | None = None,
) -> list[dict[str, Any]]:
    """Use one row per eligible identity. Return named sort keys and the first tie-break."""
    if target not in _POLICIES:
        raise ValueError("unsupported target")
    default, keys, alternatives = _POLICIES[target]
    if rank_by is not None and rank_by != default:
        if rank_by not in alternatives or (rank_by == "novelty" and not baseline):
            raise ValueError("unsupported ranking or missing baseline")
        keys = (rank_by, *(field for field in keys if field != rank_by))
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in items:
        if row.get("eligible") is not True or row.get("suspended") or row.get("withdrawn"):
            continue
        identity = row["id"].strip().casefold()
        if not identity or identity in seen:
            raise ValueError("expected distinct stable case identifiers")
        seen.add(identity)
        metrics = {key: _metric(row, key, target) for key in keys}
        result.append({**row, "sort_keys": metrics, "ranking_version": VERSION})

    def ordering(row: dict[str, Any]) -> tuple:
        # Measured zero outranks unknown. Never compare raw quantities or amounts.
        descending = tuple(
            (value is None, -value if value is not None else 0)
            for value in row["sort_keys"].values()
        )
        identifiers = ("issuer", "claim", "id") if target == "companies" else ("id",)
        return (*descending, *(str(row.get(k, "")).strip().casefold() for k in identifiers))

    result.sort(key=ordering)
    for i, row in enumerate(result):
        other = result[i + 1] if i + 1 < len(result) else None
        row["rank_reason"] = (
            next((k for k in keys if row["sort_keys"][k] != other["sort_keys"][k]), "stable_id")
            if other
            else "last_eligible"
        )
    return result
