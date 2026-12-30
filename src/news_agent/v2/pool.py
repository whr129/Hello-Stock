"""Shortlist observed public leads. No issuer votes, event writes or provider calls."""

import re
from collections.abc import Sequence

from news_agent.discovery.extraction import PROSPECTIVE, UNCERTAIN
from news_agent.discovery.ranking import rank_research
from news_agent.ingestion.dedupe import normalize_title

# A category is a retrieval hint only. It cannot establish direction or attribution.
_TOPICS = {
    "correction": (
        r"retracts?|withdraws?|restates?|corrects?|recall|recalls (?=\d)|"
        r"(?:product|vehicle|safety|food|drug|car) recalls|cancels? (?:orders?|contracts?)"
    ),
    "financial results": r"earnings|quarterly results|guidance|revenue|net income|profit warning",
    "commercial agreement": r"contracts?|orders?|licensing|supply deals?|agreements?",
    "acquisition": r"acqui(?:res?|red|sition)|merger|takeover|divest(?:s|iture)?",
    "capacity": r"capital expenditure|capex|factories|factory|plants?|data cent(?:er|re)s?|fab[s]?",
    "production": r"production|shipments?|deliveries|capacity|shortages?|supply chain",
    "regulation": r"antitrust|regulators?|sanctions?|export (?:ban|controls?)|fines?|lawsuits?",
    "operations": r"layoffs?|cuts? jobs|shutdown|outages?|breach|strike|delays?",
    "financing": r"raises? funding|bond sale|buybacks?|dividends?|debt offering",
    "launch": r"launch(?:es|ed)?|unveils?|introduces?|rolls? out|product launch",
    "partnership": r"partnerships?|partners? with|collaborat(?:es|ion)",
}
_CUES = [(topic, re.compile(rf"\b(?:{words})\b", re.I)) for topic, words in _TOPICS.items()]
_NOISE = re.compile(
    r"\b(?:price target|stock price|stock picks?|stocks? to|shares? of|analyst ratings?|"
    r"how to|top \d+|best deals?|coupon|discount|giveaway|rumou?rs?|what to watch|"
    r"investor alert|reminds investors|class action (?:alert|deadline)|after \w+ seasons?|"
    r"series finale|streaming guide|season \d+|stock (?:is )?(?:up|down|rises|falls) today)\b",
    re.I,
)
_FIGURE = re.compile(r"[$€£]\s?\d|\d(?:\.\d+)?\s*%|\d\s*(?:million|billion|mn|bn)\b", re.I)
_PERIOD = re.compile(r"\b(?:FY|Q[1-4])\s*(20\d\d)\b", re.I)
_TENTATIVE = re.compile(
    r"\b(?:propos\w+|considers?|reportedly|in talks|seeks?|plans?|if|expects?|predicts?)\b", re.I
)


def rank_leads(rows: Sequence[dict], *, limit: int = 10) -> list[dict]:
    """Use B's event ordering on temporary lead priorities, never on verified records."""
    if not 1 <= limit <= 10:
        raise ValueError("Invalid pool limit")
    candidates = {}
    priorities = []
    for row in rows:
        title = row["title"]
        # A truncated lead can hide the only mention of the matched company.
        if not row["tickers"] or _NOISE.search(title) or "?" in title or title.endswith("…"):
            continue
        topics = [topic for topic, cue in _CUES if cue.search(title)]
        if not topics:
            continue
        period = _PERIOD.search(title)
        if period and int(period[1]) < row["observed_at"].year - 1:
            continue
        tentative = any(rule.search(title) for rule in (UNCERTAIN, PROSPECTIVE, _TENTATIVE))
        quantified = bool(_FIGURE.search(title))
        priority = 2 if quantified or "correction" in topics else 1
        candidates[row["id"]] = dict(row, topics=topics, tentative=tentative, quantified=quantified)
        priorities.append(
            dict(
                id=row["id"],
                eligible=True,
                materiality=priority - int(tentative),
                recency=row["observed_at"],
            )
        )

    # Suppress repeated displays, not evidence. A repost is never an independent vote.
    seen_urls, seen_titles, tickers = set(), set(), set()
    first, rest = [], []
    for ranked in rank_research(priorities, "events"):
        row = candidates[ranked["id"]]
        title = normalize_title(row["title"])
        if title in seen_titles or row["url"] in seen_urls:
            continue
        seen_titles.add(title)
        seen_urls.add(row["url"])
        if tickers.intersection(row["tickers"]):
            rest.append(row)
        else:
            first.append(row)
            tickers.update(row["tickers"])
            if len(first) == limit:
                break
    return (first + rest)[:limit]
