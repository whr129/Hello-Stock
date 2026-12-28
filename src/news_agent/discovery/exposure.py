"""Cited hypotheses inside a single approved theme. Never infer a counterparty."""

import re


def conflicting_subject(
    excerpt: str, issuer: str | None, ticker: str | None, aliases: list
) -> bool:
    """Do not treat a different named actor as the issuer filing the statement."""
    if not issuer:
        return False
    actor = re.match(
        r"^([\w.-]+)\s+(?:placed|received|secured|won|shipped|commissioned)\b",
        excerpt,
        re.I,
    )
    return bool(
        actor and actor[1].casefold() not in {v.casefold() for v in [issuer, ticker, *aliases] if v}
    )


def _activity(fact: dict) -> str | None:
    """Require an issuer-attributed action and product in one controlled clause."""
    if (
        not fact["eligible"]
        or not fact["issuer"]
        or not fact["ticker"]
        or fact["precision"] != "instant"
        or not fact["refs"]
    ):
        return None
    subject = "|".join(re.escape(value) for value in (fact["issuer"], fact["ticker"]))
    product = re.escape(fact["product"])
    terms = {
        ("buyer", "order"): ("purchase", r"placed", r"orders?"),
        ("manufacturer", "shipment"): ("shipment", r"shipped", r"(?:modules?|units?|systems?)"),
        ("supplier", "order"): ("orders", r"received|secured|won", r"orders?"),
    }.get((fact["role"], fact["action"]))
    if terms is None:
        return None
    activity, verb, object_ = terms
    clause = rf"(?:{subject})\s+(?:{verb})\s+{product}\s+(?:production\s+)?{object_}"
    amount = fact["attributes"].get("original")
    quantity = rf"\s+of\s+{re.escape(amount)}" if amount else ""
    # A second clause, paraphrase or qualification needs its own review.
    tail = rf"(?:\s+for\s+production)?{quantity}\s+in\s+{re.escape(fact['period'])}[.]?"
    return activity if re.fullmatch(clause + tail, fact["excerpt"], re.I) else None


def indirect_path(own: dict, witnesses: list[dict]) -> dict | None:
    """Link two distinct disclosures by product and period only, with a break condition."""
    if _activity(own) != "orders":
        return None
    leads = [
        (activity, other)
        for other in witnesses
        if other["issuer"] != own["issuer"]
        and other["event"] != own["event"]
        and other["product"].casefold() == own["product"].casefold()
        and other["period"] == own["period"]
        and not set(other["refs"]).intersection(own["refs"])
        and (activity := _activity(other)) in {"purchase", "shipment"}
    ]
    if not leads:
        return None
    activity, other = min(leads, key=lambda pair: (pair[0] != "purchase", pair[1]["id"]))

    def step(fact, kind):
        return {
            key: fact[key]
            for key in ("issuer", "ticker", "publisher", "published_at", "observed_at", "refs")
        } | {"activity": kind, "basis": "disclosed"}

    return dict(
        product=own["product"],
        period=own["period"],
        demand=step(other, activity),
        supplier=step(own, "orders"),
        basis="inferred",
        direction="potential benefit",
        customer=None,
        contract=None,
        revenue_share=None,
        attention=None,
        risk="The orders could relate to a different project. No customer link is established.",
        question="Do later shipments confirm that these orders became sales?",
    )
