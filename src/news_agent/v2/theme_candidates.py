"""Group public news for private review. Never change evidence or grant issuer votes."""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence

from news_agent.discovery.extraction import ACTIONS, NEGATIVE, PROSPECTIVE, UNCERTAIN
from news_agent.ingestion.dedupe import (
    REWRITE_WINDOW,
    exact_content_key,
    fuse_ranks,
    normalize_title,
    rewrite_key,
)
from news_agent.research.extraction import extract_sectors
from news_agent.v2.models import MarketObservation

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
            )
        ),
    )


def _compatible(row: MarketObservation, prior: MarketObservation) -> bool:
    return abs(prior.published_at - row.published_at) <= REWRITE_WINDOW and _context(
        row
    ) == _context(prior)


def _ranked(scores: Counter) -> list[int]:
    return [key for key, _ in scores.most_common(100)]


def group_news(
    rows: Sequence[tuple[MarketObservation, list[str]]],
    dense: dict[int, list[int]],
    sectors: dict[str, tuple[str, ...]],
) -> tuple[list[tuple[str, tuple[int, ...]]], dict[str, int]]:
    """Rank prior anchors with English title lexemes, local body TF-IDF and optional pgvector."""
    docs = [Counter(re.findall(r"\w+", (row.excerpt or "").lower())[:160]) for row, _ in rows]
    freq = Counter(word for doc in docs for word in doc)
    # Bound high-frequency postings from boilerplate. Small batches retain all terms.
    idf = {
        word: 1 + math.log((len(rows) + 1) / (count + 1))
        for word, count in freq.items()
        if count <= max(32, len(rows) // 10)
    }
    lexical, postings = defaultdict(list), defaultdict(list)
    anchors, copies = {}, defaultdict(list)
    stats = dict(
        observations=len(rows),
        local_vectors=0,
        dense_vectors=len(dense),
        exact_copies=0,
        hybrid_copies=0,
        shortlisted=0,
    )
    for (row, terms), doc in zip(rows, docs, strict=True):
        weights = {k: v * idf[k] for k, v in doc.items() if k in idf}
        stats["local_vectors"] += bool(weights)
        exact, editorial = _proofs(row)
        if exact and any(_compatible(row, anchors[key][0]) for key in copies[exact]):
            stats["exact_copies"] += 1
            continue
        norm = math.hypot(*weights.values())
        cosine = Counter()
        for word in weights:
            weights[word] /= norm
            for key, other in postings[word]:
                cosine[key] += weights[word] * other
        titles = Counter(key for term in terms for key in lexical[term])
        matches = fuse_ranks(
            _ranked(titles),
            _ranked(cosine),
            [k for k in dense.get(row.id, ()) if k in anchors],
            limit=10,
        )
        stats["shortlisted"] += len(matches)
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
        if any(
            (
                (editorial and editorial == anchors[key][1])
                or (rewrite and rewrite == anchors[key][2])
            )
            and _compatible(row, anchors[key][0])
            for key in matches
        ):
            stats["hybrid_copies"] += 1
            continue
        anchors[row.id] = row, editorial, rewrite
        if exact:
            copies[exact].append(row.id)
        for term in terms:
            lexical[term].append(row.id)
        for word, weight in weights.items():
            postings[word].append((row.id, weight))

    return _leads([row for row, _, _ in anchors.values()], sectors), stats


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
