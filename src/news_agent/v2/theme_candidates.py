"""Group public news for private review. Never change evidence or grant issuer votes."""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence

from news_agent.discovery.extraction import ACTIONS, NEGATIVE, PROSPECTIVE, UNCERTAIN
from news_agent.ingestion.dedupe import (
    REVISION,
    REWRITE_WINDOW,
    exact_content_key,
    financial_wording,
    fuse_ranks,
    normalize_title,
    rewrite_key,
    syndication_key,
)
from news_agent.research.extraction import extract_sectors
from news_agent.v2.models import MarketObservation
from news_agent.v2.registry import Registry

STOP_WORDS = set(
    "the a an and or in on to of for with from at by as is are was be this "
    "that it its new says said stock stocks shares company market markets".split()
)


def candidate_phrases(title: str) -> set[str]:
    words = re.findall(r"[a-z][a-z-]{2,}", title.lower())
    return {
        " ".join(pair)
        for pair in zip(words, words[1:], strict=False)
        if not any(word in STOP_WORDS for word in pair)
    }


def _mechanisms(row: MarketObservation, sectors: dict) -> set[str]:
    lead = row.title + " " + re.split(r"[.!?\n]", (row.excerpt or "")[:500], maxsplit=1)[0]
    if UNCERTAIN.search(lead) or PROSPECTIVE.search(lead) or "?" in row.title:
        return set()
    actions = [k for k, pattern in ACTIONS.items() if re.search(rf"\b(?:{pattern})\b", lead, re.I)]
    if len(actions) != 1 or actions[0] in NEGATIVE | {"correction"}:
        return set()
    return {f"{sector.lower()} {actions[0]}" for sector in extract_sectors(lead, sectors)}


def _proofs(row: MarketObservation) -> tuple:
    meta = row.metadata_json
    body = normalize_title(row.excerpt or "")
    if len(row.excerpt or "") >= 8000:
        return meta.get("copy_key"), None
    exact = exact_content_key(row.title, body)
    if not exact or row.revision != 1:
        return exact, None
    # An editorial headline change needs the same substantive, complete body and context.
    if len(body) >= 64:
        title = re.sub(r"^(?:breaking|exclusive):\s*| today$", "", normalize_title(row.title))
        return exact, (title, body)
    return exact, None


def _context(row: MarketObservation) -> tuple:
    return (
        row.revision,
        *(
            row.metadata_json.get(k)
            for k in (
                "issuer_id",
                "fiscal_period",
                "accession_number",
                "release_id",
                "event_type",
                "filing_form",
                "filing_items",
                "tickers",
                "scope_id",
            )
        ),
    )


def _compatible(row: MarketObservation, prior: MarketObservation) -> bool:
    left = prior.published_at or prior.observed_at
    right = row.published_at or row.observed_at
    return abs(left - right) <= REWRITE_WINDOW and _context(row) == _context(prior)


def _ranked(scores: Counter) -> list[int]:
    return [key for key, _ in scores.most_common(100)]


def group_news(
    rows: Sequence[tuple[MarketObservation, list[str]]],
    dense: dict[int, list[int]],
    sectors: dict[str, tuple[str, ...]],
) -> tuple[list[tuple[str, tuple[int, ...]]], dict[str, int]]:
    groups, stats = story_matches(rows, dense)
    return _leads([row for row, _ in rows if row.id not in groups], sectors), stats


_QUARTERS = {"first": "q1", "second": "q2", "third": "q3", "fourth": "q4"}


def _claim(row: MarketObservation, registry: Registry | None) -> tuple | None:
    """Restrict headline-only equivalence to complete, ordered, numeric company claims."""
    if not registry or len(row.excerpt or "") >= 8000:
        return None
    parts = re.fullmatch(
        r"(.{1,128}?) (raises|lifts|increases|cuts|lowers|reduces|announces) (.+)",
        row.title,
        re.I,
    )
    if not parts:
        return None
    subject, verb, claim = parts.groups()
    company = registry.find(subject)
    if not company or (
        subject.upper().lstrip("$") in (company.ticker, *company.aliases)
        and not subject.lstrip("$").isupper()
    ):
        return None
    text = financial_wording(normalize_title(verb + " " + claim))
    text = re.sub(r"\b(first|second|third|fourth)[ -]quarter\b", lambda m: _QUARTERS[m[1]], text)
    text = re.sub(r"\b(q[1-4]) sales outlook\b", r"\1 revenue outlook", text)
    body = normalize_title(row.excerpt or "")
    if (
        not re.search(r"\b(outlook|dividend|buyback)\b", text)
        or not re.search(r"\d", text + body)
        or any(mark in text + body for mark in ("?", "...", "…"))
    ):
        return None
    return company.issuer_id, text, financial_wording(body)


def story_matches(
    rows: Sequence[tuple[MarketObservation, list[str]]],
    dense: dict[int, list[int]],
    registry: Registry | None = None,
    fresh: set[int] | None = None,
) -> tuple[dict[int, tuple[int, str]], dict[str, int]]:
    """Only compare against direct anchors. Never turn a candidate into event evidence."""
    claims = [_claim(row, registry) for row, _ in rows]
    docs = [
        Counter(
            re.findall(r"\w+", " ".join(claim) if claim else (row.excerpt or row.title).lower())[
                :160
            ]
        )
        for (row, _), claim in zip(rows, claims, strict=True)
    ]
    freq = Counter(word for doc in docs for word in doc)
    # Bound high-frequency postings from boilerplate. Small batches retain all terms.
    idf = {
        word: 1 + math.log((len(rows) + 1) / (count + 1))
        for word, count in freq.items()
        if count <= max(32, len(rows) // 10)
    }
    lexical, postings = defaultdict(list), defaultdict(list)
    anchors, copies, groups = {}, defaultdict(list), {}
    syndicated = defaultdict(list)
    stats = dict(
        observations=len(rows),
        local_vectors=0,
        dense_vectors=len(dense),
        exact_copies=0,
        hybrid_copies=0,
        shortlisted=0,
    )
    for (row, terms), doc, claim in zip(rows, docs, claims, strict=True):
        weights = {k: v * idf[k] for k, v in doc.items() if k in idf}
        stats["local_vectors"] += bool(weights)
        if (
            row.revision != 1
            or row.metadata_json.get("withdrawn")
            or REVISION.search(normalize_title(row.title + " " + (row.excerpt or "")))
        ):
            continue
        existing = row.metadata_json.get("story_root_id")
        if existing in anchors and _compatible(row, anchors[existing][0]):
            groups[row.id] = (existing, row.metadata_json["story_match"])
            continue
        compare = fresh is None or row.id in fresh
        exact, editorial = _proofs(row)
        if compare and exact:
            root = next((key for key in copies[exact] if _compatible(row, anchors[key][0])), None)
            if root is not None:
                groups[row.id] = (root, "exact")
                continue
        syndication = syndication_key(row.title, row.url) if len(row.excerpt or "") < 8000 else None
        syndicated_content = syndication, normalize_title(row.excerpt or "")
        if compare and syndication:
            root = next(
                (
                    key
                    for key in syndicated[syndicated_content]
                    if _compatible(row, anchors[key][0])
                    and (
                        normalize_title(row.title) != syndication
                        or normalize_title(anchors[key][0].title) != syndication
                    )
                ),
                None,
            )
            if root is not None:
                groups[row.id] = (root, "hybrid")
                continue
        norm = math.hypot(*weights.values())
        for word in weights:
            weights[word] /= norm
        issuer = row.metadata_json.get("issuer_id")
        rewrite = (
            rewrite_key(
                row.title,
                row.excerpt,
                issuers=[issuer],
                publisher=row.origin,
                metadata=row.metadata_json,
            )
            if issuer and editorial
            else None
        )
        if compare and (editorial or rewrite or claim):
            cosine = Counter()
            for word, weight in weights.items():
                for key, other in postings[word]:
                    cosine[key] += weight * other
            titles = Counter(key for term in terms for key in lexical[term])
            matches = fuse_ranks(
                _ranked(titles),
                _ranked(cosine),
                [k for k in dense.get(row.id, ()) if k in anchors],
                limit=10,
            )
            stats["shortlisted"] += len(matches)
            for key in matches:
                other, edit, paraphrase, statement = anchors[key]
                if _compatible(row, other) and (
                    (editorial and editorial == edit)
                    or (rewrite and rewrite == paraphrase)
                    or (claim and claim == statement)
                ):
                    groups[row.id] = (key, "hybrid")
                    break
            if row.id in groups:
                continue
        anchors[row.id] = row, editorial, rewrite, claim
        if syndication:
            syndicated[syndicated_content].append(row.id)
        if exact:
            copies[exact].append(row.id)
        for term in terms:
            lexical[term].append(row.id)
        for word, weight in weights.items():
            postings[word].append((row.id, weight))

    for _, method in groups.values():
        stats[method + "_copies"] += 1
    return groups, stats


def _leads(rows: list[MarketObservation], sectors: dict) -> list[tuple[str, tuple[int, ...]]]:
    groups, mechanisms = defaultdict(dict), set()
    for row in rows:
        labels = _mechanisms(row, sectors)
        mechanisms.update(labels)
        for phrase in candidate_phrases(row.title) | labels:
            host = row.origin.lower().removeprefix("www.")
            groups[phrase].setdefault(host, row)
    leads = []
    seen = set()
    for phrase in sorted(groups, key=lambda p: (-len(groups[p]), p not in mechanisms, p)):
        support = list(groups[phrase].values())
        if len(support) < 3:
            break
        # A retitled wire story cannot supply three witnesses even when the merge is uncertain.
        bodies = {normalize_title(r.excerpt or r.title) for r in support}
        if len(bodies) < 3 or len({normalize_title(r.title) for r in support}) < 3:
            continue
        ids = tuple(row.id for row in support)
        if ids not in seen:
            leads.append((phrase, ids))
            seen.add(ids)
    return leads
