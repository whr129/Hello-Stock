"""Isolated daily selection from a reviewed GDELT Article List extract."""

import re
from collections.abc import Mapping, Sequence
from datetime import datetime

from news_agent.bot.public_evidence import display_evidence
from news_agent.discovery.coverage import Policy
from news_agent.discovery.proposal_contracts import Request
from news_agent.discovery.selection import selection_request
from news_agent.v2.pilot_sources import GAL
from news_agent.v2.pool import _TOPICS
from news_agent.v2.scoring import input_digest

GAL_TERMS = "https://gdeltproject.org/about.html"


def pool_request(
    rows: Sequence[dict],
    *,
    model: str,
    cutoff: datetime,
    at: datetime,
    policy: Policy | None,
    reviewed: Mapping[str, str],
) -> Request:
    """Only matching title digests from an independently reviewed extract may leave the host."""
    allow_titles = (
        policy is not None
        and policy.source == GAL
        and policy.rights_ref == GAL_TERMS
        and policy.admits(GAL, at)
        and policy.allows(at, "model", "quote")
    )
    candidates = []
    for row in rows:
        age = (cutoff - row["observed_at"]).total_seconds() / 3600
        tickers = row["tickers"]
        topics = row["topics"]
        if (
            not 0 <= age <= 25
            or type(tickers) is not list
            or not 1 <= len(tickers) <= 149
            or any(
                type(t) is not str or not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", t) for t in tickers
            )
            or type(topics) is not list
            or not 1 <= len(topics) <= len(_TOPICS)
            or any(type(t) is not str or t not in _TOPICS for t in topics)
            or type(row["tentative"]) is not bool
            or type(row["quantified"]) is not bool
        ):
            raise ValueError("Invalid discovery lead signals")
        signals = {
            "symbol_hints": tickers,
            "business_cues": topics,
            "possibly_conditional": row["tentative"],
            "figure_mentioned": row["quantified"],
            "observed_hours_ago": round(age, 1),
        }
        title = row["title"]
        if (
            allow_titles
            and row.get("feed") == GAL
            and row.get("scope_id")
            and isinstance(title, str)
            and len(title) <= min(policy.quote_limit, 220)
            and reviewed.get(row["id"]) == input_digest({"scope": row["scope_id"], "title": title})
            and display_evidence(title, row["url"]) == (title, row["url"])
        ):
            signals["headline"] = title
        candidates.append(signals)
    return selection_request(
        {
            "skill": "daily-research",
            "limit": 2,
            "attribution": "The GDELT Project — https://www.gdeltproject.org/",
            "scope": (
                "Unverified leads for private follow-up. Tickers are possible matches. "
                "No publication dates or independent confirmation. Prioritize concrete business "
                "changes attributable to a matched company. Avoid commentary and repeats."
            ),
            "candidates": candidates,
        },
        model,
    )
