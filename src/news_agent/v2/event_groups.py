"""Private event identities. Joining reports never creates another independent issuer."""

import re

from news_agent.discovery import reported_events
from news_agent.discovery.article_events import ArticleCandidate
from news_agent.ingestion.dedupe import normalize_title
from news_agent.v2.registry import Registry
from news_agent.v2.scoring import input_digest


def matches_hint(candidate: ArticleCandidate, registry: Registry, tickers: list[str]) -> bool:
    return any(
        (company := registry.find(name)) and company.ticker in tickers
        for name in candidate.companies
    )


def describe(
    candidate: ArticleCandidate, paragraphs: tuple[str, ...], registry: Registry, observation: int,
) -> dict:
    """Use the same subject and passage rules for issuer and publisher receipts."""
    event = reported_events.structured(candidate, paragraphs)
    passage = "\n".join(paragraphs[i - 1] for i in candidate.paragraphs)
    companies = [registry.find(name) for name in candidate.companies]
    event["tickers"] = sorted({c.ticker for c in companies if c})
    parties = sorted(
        c.issuer_id if c else "name:" + normalize_title(name)
        for name, c in zip(candidate.companies, companies, strict=True)
    )
    # Never merge two deals on headline similarity, sector, or ticker alone.
    identity = dict(action=candidate.action, parties=parties)
    metric = re.fullmatch(
        r"(.+?) (?:has )?(?:reported|posted) (?:its )?(revenue|profit|loss|earnings) of "
        r"(?:USD |EUR |US\$|€)\d+(?:\.\d+)?(?: ?(?:million|billion|bn|[mbk]))?"
        r" (?:in|for) (?:Q[1-4] |FY ?)\d{4}[.!]?", passage, re.I,
    )
    if (
        metric and candidate.action == "earnings" and len(parties) == 1 and companies[0]
        and registry.find(metric[1]) == companies[0] and event.get("amount")
        and event.get("period")
    ):
        identity.update(
            metric=metric[2].lower(), currency=event["currency"],
            period=event["period"].upper().replace(" ", ""),
        )
        event["metric"] = identity["metric"]
        event["comparison_id"] = input_digest(identity)
        amount = event["amount"]
        identity["amount"] = amount.rstrip("0").rstrip(".") if "." in amount else amount
    else:
        identity["passage"] = normalize_title(passage)
        if len(identity["passage"]) < 64:
            identity["observation"] = observation
    event["event_id"] = input_digest(identity)
    return event


def group_events(receipts: list[dict]) -> list[dict]:
    """Fold current receipts only. Removing a source removes its support immediately."""
    groups = {}
    claims: dict[str, set[str]] = {}
    for receipt in receipts:
        for event in receipt["events"]:
            key = event["event_id"]
            if comparison := event.get("comparison_id"):
                claims.setdefault(comparison, set()).add(key)
            group = groups.setdefault(key, dict(
                event_id=key, action=event["action"], tickers=event["tickers"],
                status="reported_unverified", issuing_tickers=[], evidence=[],
            ))
            if receipt["status"] == "issuer_release":
                group["status"] = "issuer_release"
                if receipt["issuer_ticker"] not in group["issuing_tickers"]:
                    group["issuing_tickers"].append(receipt["issuer_ticker"])
            group["evidence"].append({
                **{k: v for k, v in receipt.items() if k not in ("events", "quotes")},
                "event": event,
                "quotes": {i: receipt["quotes"][i] for i in event["paragraphs"]
                           if i in receipt["quotes"]},
            })
    for keys in claims.values():
        if len(keys) > 1:
            for key in keys:
                groups[key]["status"] = "conflict"
    return list(groups.values())
