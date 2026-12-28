"""P1 comparison for a frozen B shortlist. No ranking, model or delivery authority."""

from datetime import datetime

from .ranking import VERSION


def explain_selection(
    ranking: dict,
    themes: dict,
    opposition: dict,
    *,
    selected: str,
    displayed: tuple[str, ...],
    attention: dict | None = None,
) -> dict:
    """Explain a selected company and the first omitted alternative on one read pin.

    The caller supplies the restricted company's theme and targeted contrary lookup.
    Missing measurements remain explicit. Keep the exposure and sector evidence separate.
    """
    if not ranking.get("read_pin") or any(
        page.get("status") != "ok"
        or page.get("read_pin") != ranking["read_pin"]
        or page.get("as_of") != ranking["as_of"]
        for page in (ranking, themes, opposition)
    ):
        raise ValueError("incompatible research records")
    if opposition.get("next_cursor") or opposition.get("corrections"):
        raise ValueError("finish contrary review first")
    rows = ranking["items"]
    ids = [r["id"] for r in rows]
    if (
        not 1 <= len(displayed) <= 2
        or selected not in displayed
        or len(set(displayed)) != len(displayed)
        or tuple(ids[: len(displayed)]) != displayed
        or len(set(ids)) != len(ids)
        or len(ids) > 10
        or any(
            not r.get("eligible")
            or r.get("ranking_version") != VERSION
            or not r.get("refs")
            or r.get("withdrawn")
            for r in rows
        )
    ):
        raise ValueError("require a frozen B selection")
    row = rows[ids.index(selected)]
    theme = next(
        (
            t
            for t in themes["items"]
            if t["title"] == row["theme"] and row["claim"] in t["support"] and t.get("eligible")
        ),
        None,
    )
    if not theme or not set(row["refs"]) <= set(theme["refs"]):
        raise ValueError("missing permitted theme support")
    alternative = rows[len(displayed)] if len(displayed) < len(rows) else None
    key = None
    if alternative:
        key = next(
            (k for k, v in row["sort_keys"].items() if v != alternative["sort_keys"][k]),
            "stable_id",
        )
    challenges = [f for f in opposition["items"] if f["issuer"] == row["issuer"]]
    if any(
        not f.get("refs")
        or f["action"] not in {"correction", "cancellation", "delay", "withdrawal"}
        for f in challenges
    ):
        raise ValueError("expected attributed contrary evidence")
    dimensions = {}

    def observation(name, value, refs, limitation):
        dimensions[name] = dict(
            value=value,
            refs=list(dict.fromkeys(refs)) if value is not None else [],
            limitation=limitation,
        )

    evidence = row["refs"]
    observation("novelty", row.get("novelty"), evidence, "Requires a compatible earlier cutoff.")
    observation(
        "momentum",
        theme.get("weekly_change") if theme["comparable"] else None,
        theme["refs"],
        "Participation change alone cannot establish revenue growth.",
    )
    observation(
        "materiality",
        row.get("materiality"),
        evidence,
        "Event assessment only. Segment share requires a comparable denominator.",
    )
    observation(
        "confirmation",
        theme["independent_issuers"],
        theme["refs"],
        "A named contract needs separate evidence.",
    )
    observation("exposure", row["role"] if row["disclosed"] else None, evidence, row["risk"])
    peer_value, peer_refs = None, []
    if attention and attention.get("target_ref"):
        if (
            attention["issuer_id"] != row["issuer"]
            or attention["as_of"] != datetime.fromisoformat(ranking["as_of"]).date().isoformat()
        ):
            raise ValueError("incompatible peer evidence")
        peer_value = {field: attention[field] for field in ("analysts", "reports", "label")}
        peer_refs = [attention["target_ref"], *attention["analyst_refs"], *attention["report_refs"]]
    observation("attention", peer_value, peer_refs, "No inference about valuation.")
    observation(
        "contradiction",
        [dict(action=f["action"], known_at=f["recency"]) for f in challenges] or None,
        [ref for f in challenges for ref in f["refs"]],
        "A search with no results does not confirm a claim.",
    )
    return dict(
        selected=selected,
        alternative=alternative["id"] if alternative else None,
        alternative_refs=alternative["refs"] if alternative else [],
        difference=key,
        reassess=bool(challenges),
        dimensions=dimensions,
        next_question=row["question"],
    )
