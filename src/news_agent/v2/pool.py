"""Shortlist observed public leads. No issuer votes, event writes or provider calls."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from datetime import datetime, timedelta
from functools import lru_cache
from urllib.parse import urlsplit

from news_agent.discovery.extraction import PROSPECTIVE, UNCERTAIN
from news_agent.discovery.ranking import rank_research
from news_agent.ingestion.business_cues import additional_topic, outage_notice, review_candidate
from news_agent.ingestion.dedupe import REVISION, REWRITE_WINDOW, normalize_title, syndication_key
from news_agent.v2.feed_catalog import ISSUER_FEEDS, company_term
from news_agent.v2.registry import Company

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

_INCIDENTAL = re.compile(
    r"^(?:['’]s)?\s+(?:groups?|pages?|channels?|accounts?(?!\s+for\b)|posts?|profiles?|fan clubs?|"
    r"suppliers?|vendors?|resellers?|rivals?|competitors?|customers?|"
    r"(?:chips?|devices?|phones?|products?)\s+(?:heist|theft|stolen))\b",
    re.I,
)
_CHANNEL = re.compile(
    r"\b(?:via|using|used|powered by|built on|compatible with|available (?:on|at)|sold (?:on|at)|"
    r"por meio de|lewat|prin|через|"
    r"(?:post(?:s|ed)?|shar(?:e|es|ed)|stream(?:s|ed)?|watch|follow|live)"
    r"(?:\s+\w+){0,3}\s+on|en direct sur|disponible en|disponivel no|"
    r"compared (?:to|with)|compares? (?:to|with)|versus|vs\.?)\s+$",
    re.I,
)
_SOCIAL_CONTEXT = re.compile(
    r"(?:\b(?:followers?|seguidores|abonn[ée]s|follower|status|fotos?|videos?|"
    r"message|post|posted|posts|kritik|teilte|subscribers?)"
    r"(?:\s+(?:on|auf|sur|en|no|de|do|bei))?|\b(?:lewat|v[íi]a|chủ|por|по))\s+$",
    re.I,
)
_SOCIAL_LABEL = re.compile(
    r"^[\s-]+(?:followers?|subscribers?|gruppe|channel|perfil|cuenta|yazışmalar\w*|"
    r"threat|scam|hoax)\b",
    re.I,
)
_BACKGROUND = re.compile(r"\bsame (?:time|day|week) as\s+(?:the\s+)?$", re.I)
_INTRO = re.compile(r"^(?:in the wake of|following|after)\s+(?:the\s+)?$", re.I)
_SEPARATE_INCIDENT = re.compile(
    r",\s+[^,]{1,65}\b(?:avoid(?:ed|s)|fends? off|foils?|thwarts?|"
    r"blocked attacks?|unsuccessful (?:hacks?|attacks?))\b",
    re.I,
)
_PRIOR_INCIDENT = re.compile(
    r"^(?:['’]s)?\s+(?:(?:AI|data|security|cyber|service)\s+){0,2}"
    r"(?:breach|hack|attack|outage|scandal)\b",
    re.I,
)
_OTHER_LAUNCH = re.compile(
    r"\b(?:launch(?:es|ed)?|unveils?|introduces?|rolls? out|releases?)\b"
    r"(?!\s+(?:of|countdown|pad|window|delay)\b).{0,120}$",
    re.I,
)
_STOLEN_GOODS = re.compile(r"\b(?:stolen|arrested with|seized)\s+$", re.I)
_SEIZED_PRODUCTS = re.compile(
    r"\b(?:zaplijeni\w+|заплен\w+|украден\w+|έκλεψαν)\b", re.I
)
_PRODUCT_REFERENCE = re.compile(
    r"(?:\b(?:chips?|чип\w*|τσιπ)\s+(?:(?:на|της|της εταιρείας)\s+)?)$", re.I
)
_COMPETITOR_REFERENCE = re.compile(r"\bконкурент(?:а|ом)?\s+$", re.I)
_CLAUSE = re.compile(r"[;!?—]|\b(?:while|whereas|but|as)\s+", re.I)
_PLATFORM_IMPACT = re.compile(
    r"^\s+(?:groups?|pages?|channels?|accounts?|profiles?)\s+"
    r"(?:\w+\s+){0,4}(?:outages?|breach|hacked|compromised|disrupted|disabled)\b",
    re.I,
)
_INVOLVED = re.compile(
    r"\b(?:with|alongside|against|into|from|investigat(?:es?|ion of)|probe (?:of|into)|"
    r"lawsuit against|deal with|order from|partnership with)\s+$",
    re.I,
)
_ACTS = re.compile(
    r"^\s+(?:launches|unveils|reports|confirms|announces|faces|wins|signs|"
    r"sues|sued|partners|outage|breach|recalls|shipments|deliveries|data cent(?:er|re))\b",
    re.I,
)


def _mention(company: Company, title: str) -> re.Match | None:
    names, symbols = _patterns(
        (company.name.strip(), *company.news_names), (company.ticker, *company.aliases)
    )
    # A parenthesized ticker is a label on the name, never a second independent role.
    for match in list(names.finditer(title)) or symbols.finditer(title):
        prefix = title[: match.start()]
        before = _CLAUSE.split(prefix)[-1]
        after = title[match.end() :]
        if _PRIOR_INCIDENT.search(after) and (
            _BACKGROUND.search(prefix)
            or (_INTRO.search(prefix) and _SEPARATE_INCIDENT.search(after))
        ):
            continue
        if _PLATFORM_IMPACT.search(after):
            return match
        if _STOLEN_GOODS.search(before) and re.match(r"\s+(?:chips|phones|devices)\b", after, re.I):
            continue
        if _SEIZED_PRODUCTS.search(prefix) and (
            _PRODUCT_REFERENCE.search(prefix) or re.match(r"\s+čip\w*", after, re.I)
        ):
            continue
        if _COMPETITOR_REFERENCE.search(before):
            continue
        if match[0].casefold() in {"instagram", "facebook", "whatsapp", "youtube"} and (
            _SOCIAL_CONTEXT.search(prefix)
            or _SOCIAL_LABEL.search(after)
            or (
                prefix.casefold() in {"sur ", "auf ", "en ", "no ", "on "} and after.startswith(",")
            )
        ):
            continue
        if _INCIDENTAL.search(after) or _CHANNEL.search(before):
            continue
        if _INVOLVED.search(before) or _ACTS.search(after) or after.startswith("-backed"):
            return match
        launch = _OTHER_LAUNCH.search(before)
        if not launch:
            return match
        # A known subsidiary can be the object of its own parent's announcement.
        actor = re.split(r",\s+|\s+and\s+", before[: launch.start()].strip(), flags=re.I)[-1]
        if len(actor) >= 4 and company.name.casefold().startswith(actor.casefold() + " "):
            return match
    return None


@lru_cache(maxsize=256)
def _patterns(names: tuple[str, ...], tickers: tuple[str, ...]) -> tuple[re.Pattern, re.Pattern]:
    names_pattern = "|".join(map(re.escape, sorted(set(names), key=len, reverse=True)))
    symbols = "|".join(map(re.escape, tickers))
    return (
        re.compile(company_term(names_pattern), re.I),
        re.compile(company_term(rf"(?:\$|NASDAQ:\s*)?(?:{symbols})")),
    )


def headline_mentions(company: Company, title: str) -> bool:
    return _mention(company, title) is not None


def attributed_leads(
    rows: Sequence[dict], members: Sequence[Company], *, target: str | None = None
) -> list[dict]:
    """Remove incidental ticker hints before either ranker, never add a new issuer."""
    companies = {m.ticker: m for m in members}
    result = []
    for row in rows:
        title = row["title"]
        mentions = {
            ticker: match
            for ticker in row["tickers"]
            if ticker in companies and (match := _mention(companies[ticker], title))
        }
        if mentions and (target is None or target in mentions):
            led = any(not title[: m.start()].strip(" \"'“‘$") for m in mentions.values())
            lead = dict(row, tickers=list(mentions), company_led=led)
            if len(mentions) == 1 and row.get("revision", 1) == 1 and outage_notice(title):
                company = companies[next(iter(mentions))]
                if len(company.news_names) > 1 and not REVISION.search(title.casefold()):
                    names, _ = _patterns(tuple(company.news_names), (company.ticker,))
                    services = {m[0].casefold() for m in names.finditer(title)}
                    if len(services) >= 2:
                        lead["outage_services"] = tuple(sorted(services))
            result.append(lead)
    return result


def reading_group(row: dict) -> tuple[tuple, timedelta] | None:
    """Group repeated notices for reading without merging or discarding sources."""
    if row.get("revision", 1) != 1:
        return None
    services = row.get("outage_services")
    prefix = services or syndication_key(row["title"], row.get("url"))
    if not prefix:
        return None
    key = prefix, tuple(sorted(row["tickers"])), row.get("scope_id")
    return key, timedelta(hours=6) if services else REWRITE_WINDOW


def _screen(
    rows: Iterable[dict], *, prefer_source: bool = False, for_review: bool = False
) -> Iterator[dict]:
    def order(row: dict) -> tuple:
        return (_origin(row)[0] if prefer_source else 0, row["observed_at"], row["id"])

    stories = set()
    syndicated = defaultdict(list)
    for row in sorted(rows, key=order, reverse=True):
        story = row.get("scope_id"), row.get("story_id", row["id"])
        if story in stories:
            continue
        title = row["title"]
        # A truncated lead can hide the only mention of the matched company.
        if (
            not row["tickers"]
            or _NOISE.search(title)
            or re.search("[?？]", title)
            or title.endswith(("…", "..."))
        ):
            continue
        topics = [topic for topic, cue in _CUES if cue.search(title)]
        supplemental = not topics
        if supplemental:
            if hint := additional_topic(title):
                topics = [hint]
            elif not for_review or not review_candidate(
                title,
                prominent=bool(
                    row.get("company_led") or len(row["tickers"]) > 1 or _FIGURE.search(title)
                ),
            ):
                continue
        period = _PERIOD.search(title)
        if period and int(period[1]) < row["observed_at"].year - 1:
            continue
        if group := reading_group(row):
            key, window = group
            if any(abs(row["observed_at"] - stamp) <= window for stamp in syndicated[key]):
                continue
            syndicated[key].append(row["observed_at"])
        tentative = any(rule.search(title) for rule in (UNCERTAIN, PROSPECTIVE, _TENTATIVE))
        quantified = bool(_FIGURE.search(title))
        stories.add(story)
        yield dict(
            row,
            topics=topics,
            tentative=tentative,
            quantified=quantified,
            supplemental=supplemental,
        )


def rank_leads(rows: Sequence[dict], *, limit: int = 10) -> list[dict]:
    """Use B's event ordering on temporary lead priorities, never on verified records."""
    candidates = {}
    priorities = []
    for row in _screen(rows):
        priority = 2 if row["quantified"] or "correction" in row["topics"] else 1
        candidates[row["id"]] = row
        priorities.append(
            dict(
                id=row["id"],
                eligible=True,
                materiality=priority - int(row["tentative"]),
                recency=row["observed_at"],
            )
        )

    ordered = (candidates[r["id"]] for r in rank_research(priorities, "events"))
    return _diverse(ordered, limit)


def _diverse(ordered: Iterable[dict], limit: int) -> list[dict]:
    if not 1 <= limit <= 10:
        raise ValueError("Invalid pool limit")
    # Suppress repeated displays, not evidence. A repost is never an independent vote.
    seen_urls, seen_titles, tickers = set(), set(), set()
    first, rest = [], []
    for row in ordered:
        title = normalize_title(row["title"])
        if row.get("revision", 1) > 1:
            title = (title, row["id"])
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


# B2 uses the same candidates as B. These weights describe research priority only.
_ACTION = re.compile(
    r"\b(?:approves?|approved|wins?|won|secures?|secured|signs?|signed|orders?|"
    r"awards?|awarded|builds?|opens?|halts?|stalls?|ends?|cuts?|raises?|raised|"
    r"expands?|expanded|recalls?|acquires?|launches|unveils?|sues?|sued|files?|"
    r"reports?|discloses?|confirms?|announces?|announced|blocks?|disrupts?|"
    r"investigates?|probe|outage|breach|layoffs?|shutdown)\b",
    re.I,
)
_LARGE = re.compile(r"\b\d[\d,.]*\s*(?:billion|trillion|bn)\b|[$€£]\s*\d[\d,.]*[bt]\b", re.I)
_OPINION = re.compile(
    r"\b(?:why|vs\.?|prediction|outlook for|bull case|bear case|opinion|explained|"
    r"what it means|stocks?|investors?|portfolio|my|your|yield)\b",
    re.I,
)
_REPORTING = {"reuters.com", "apnews.com", "bloomberg.com", "wsj.com", "ft.com"}
_ISSUER_HOST = {
    ticker: urlsplit(feed[0]).netloc.removeprefix("www.") for ticker, feed in ISSUER_FEEDS.items()
}
_AMOUNT = re.compile(r"[$€£]\s*\d[\d,.]*(?:\s*(?:billion|million|bn|mn|[bm])\b)?|\d[\d,.]*%")
_CREDIT = re.compile(r"\s+(?:[-|–—]\s+|\()(?:reuters|ap|ap news|bloomberg|ft|wsj)\)?$")


def _origin(row: dict) -> tuple[int, str]:
    host = (urlsplit(row["url"]).hostname or "").removeprefix("www.")
    if host.endswith(".gov"):
        return 2, ".".join(host.split(".")[-2:])
    if any(_ISSUER_HOST.get(t) == host for t in row["tickers"]):
        return 2, host
    if host in _REPORTING:
        return 1, host
    return 0, ""


def rank_leads_b2(
    rows: Sequence[dict], *, since: datetime, now: datetime, limit: int = 10
) -> list[dict]:
    """Rank only this window. Earlier observations provide a one-day repeat check."""
    if since.utcoffset() is None or now.utcoffset() is None or since > now:
        raise ValueError("Invalid lead window")
    prior = set()
    current = []
    for row in rows:
        if since <= row["observed_at"] <= now:
            current.append(row)
        elif since - timedelta(days=1) <= row["observed_at"] < since:
            prior.add(
                (
                    syndication_key(row["title"], row["url"])
                    or _CREDIT.sub("", normalize_title(row["title"])),
                    tuple(sorted(row["tickers"])),
                )
            )

    ranked = []
    origins = defaultdict(set)
    for row in _screen(current, prefer_source=True):
        title = syndication_key(row["title"], row["url"]) or _CREDIT.sub(
            "", normalize_title(row["title"])
        )
        quality, source = _origin(row)
        age = (now - row["observed_at"]).total_seconds() / 3600
        action = _ACTION.search(title)
        # Cross-reporting is a weak hint. Require matching amount, action and topic.
        amounts = _AMOUNT.findall(title)
        key = None
        if source and action and len(amounts) == len(row["tickers"]) == 1 and not row["tentative"]:
            key = (row["tickers"][0], tuple(row["topics"]), action[0], amounts[0])
            origins[key].add((source, title))
        points = (
            3 * bool(action)
            + int(row["quantified"])
            + bool(_LARGE.search(title))
            + ("correction" in row["topics"])
            + quality
            + 2 ** (1 - age / 24)
            - 2 * row["tentative"]
            - 3 * (row.get("revision", 1) == 1 and (title, tuple(sorted(row["tickers"]))) in prior)
            - 2 * bool(_OPINION.search(title))
        )
        ranked.append((row, points, key, source, title))

    for row, points, key, source, title in ranked:
        support = key is not None and any(
            other != source and text != title for other, text in origins[key]
        )
        row["lead_score"] = points + int(support)
    ordered = sorted(
        (entry[0] for entry in ranked),
        key=lambda r: (-r["lead_score"], -r["observed_at"].timestamp(), r["id"]),
    )
    return _diverse(ordered, limit)
