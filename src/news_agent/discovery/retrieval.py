"""Offline P1 passage comparison over frozen, already grouped evidence.

The caller supplies current permission decisions, exact passage references (key),
reviewed event/fact IDs, and complete quotations. Ranking never derives a
relationship, changes a grouping or authorizes a read. No provider or DB calls.
"""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from math import hypot
from typing import Literal

from news_agent.discovery.dedup import Record
from news_agent.v2.discovery import valid_embedding

type Method = Literal["lexical", "vector", "hybrid"]
type Role = Literal["support", "challenge", "revision", "context"]


@dataclass(frozen=True, kw_only=True)
class Evidence(Record):
    """A fact groups reprints, while an event also groups opposing accounts.

    Set superseded_at on the original at the time a correction became known,
    independently of whether the replacement can be quoted. A neighbor names
    a reviewed adjacent citation, e.g. the comparison total in the same release.
    """

    event: str
    fact: str
    publisher: str
    source_type: str
    published_at: datetime
    release: str
    revision: int
    role: Role = "support"
    direct: bool = True
    neighbor: str | None = None
    superseded_at: datetime | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.published_at.utcoffset() is None or (
            self.superseded_at and self.superseded_at.utcoffset() is None
        ):
            raise ValueError("Time zone required")
        if self.revision < 1 or not all(
            s.strip()
            for s in (self.release, self.event, self.fact, self.publisher, self.source_type)
        ):
            raise ValueError("Missing evidence identity")
        if self.role not in ("support", "challenge", "revision", "context"):
            raise ValueError("Unknown evidence role")


@dataclass(frozen=True)
class Query:
    text: str
    as_of: datetime
    model: str | None = None
    vector: tuple[float, ...] | None = None
    start: datetime | None = None
    issuer: str | None = None
    source_type: str | None = None
    family: str | None = None
    period: str | None = None


@dataclass(frozen=True)
class Citation:
    key: str
    text: str
    issuer: str
    publisher: str
    published_at: datetime
    known_at: datetime
    release: str
    revision: int
    period: str
    role: Role
    superseded: bool


@dataclass(frozen=True)
class Selection:
    passages: tuple[Citation, ...]
    candidates: int
    vectors: int
    missing_context: tuple[str, ...]


def _authorized(rows: Sequence[Evidence], cutoff: datetime) -> dict[str, Evidence]:
    if cutoff.utcoffset() is None:
        raise ValueError("Time zone required")
    if len({row.key for row in rows}) != len(rows):
        raise ValueError("Ambiguous citation")
    result = {}
    for row in rows:
        if (
            row.permitted
            and row.complete
            and row.text.strip()
            and max(row.published_at, row.known_at) <= cutoff
        ):
            result[row.key] = row
    return result


def _cite(row: Evidence, cutoff: datetime) -> Citation:
    return Citation(
        row.key,
        row.text,
        row.issuer_id,
        row.publisher,
        row.published_at,
        row.known_at,
        row.release,
        row.revision,
        row.period,
        row.role,
        row.superseded_at is not None and row.superseded_at <= cutoff,
    )


def exact(rows: Sequence[Evidence], key: str, *, as_of: datetime) -> Citation | None:
    """Never substitute a newer revision or expose embeddings and private pointers."""
    row = _authorized(rows, as_of).get(key)
    return _cite(row, as_of) if row else None


def _terms(text: str) -> set[str]:
    # $350m, $350bn, 3.5%, AB-12, AB-120 and BRK.B remain distinct.
    return set(re.findall(r"[$€£]?[\w]+(?:[.-]\w+)*%?", text.casefold()))


def _same_release(a: Evidence, b: Evidence) -> bool:
    return (
        a.release == b.release
        and a.revision == b.revision
        and a.publisher == b.publisher
        and a.issuer_id == b.issuer_id
        and a.period == b.period
        and a.event == b.event
    )


def select_passages(
    rows: Sequence[Evidence], query: Query, *, method: Method, k: int = 5
) -> Selection:
    """Apply identical safety, context and challenge handling to every search arm.

    Vector-only abstains without comparable vectors. Hybrid retains exact text.
    The limit includes neighboring context and opposing passages. An empty set
    of challenges means none found in scope, never confirmation.
    """
    if method not in ("lexical", "vector", "hybrid") or not 1 <= k <= 50:
        raise ValueError("Invalid retrieval policy")
    if query.as_of.utcoffset() is None or (query.start and query.start.utcoffset() is None):
        raise ValueError("Time zone required")
    terms = _terms(query.text)
    if not terms or (query.start and query.start > query.as_of):
        raise ValueError("Invalid query")
    pool = {
        row.key: row
        for row in _authorized(rows, query.as_of).values()
        if (row.superseded_at is None or row.superseded_at > query.as_of)
        and (query.start is None or query.start <= row.published_at)
        and (query.issuer is None or row.issuer_id == query.issuer)
        and (query.source_type is None or row.source_type == query.source_type)
        and (query.family is None or row.action == query.family)
    }
    origins = defaultdict(set)
    lexical, semantic = {}, {}
    embedding = query.vector if method != "lexical" and valid_embedding(query.vector) else None
    for key, row in pool.items():
        if row.origin_id:
            origins[row.event, row.fact, row.role].add(row.origin_id)
        if method != "vector":
            lexical[key] = len(terms & _terms(row.text))
        if embedding and row.usable_vector(query.model, query.as_of):
            semantic[key] = sum(a * b for a, b in zip(embedding, row.vector, strict=True)) / (
                hypot(*embedding) * hypot(*row.vector)
            )

    def priority(key: str) -> tuple:
        row = pool[key]
        return (
            row.period != query.period,
            not row.direct,
            -len(origins[row.event, row.fact, row.role]),
            -row.known_at.timestamp(),
            key,
        )

    # Fuse positive ranks only. Collapse repeated facts before they consume
    # positions in either channel, not just after taking the final top k.
    scores = defaultdict(float)
    representatives = {}
    for channel in (lexical, semantic):
        seen = set()
        for key in sorted(channel, key=lambda i: (-channel[i], priority(i))):
            row = pool[key]
            identity = row.event, row.fact, row.role
            if channel[key] <= 0 or identity in seen:
                continue
            seen.add(identity)
            scores[identity] += 1 / (60 + len(seen))
            representatives[identity] = min(representatives.get(identity, key), key, key=priority)
    ranked = sorted(representatives, key=lambda i: (-scores[i], priority(representatives[i])))
    # Search vetted opposing claims separately, even if phrased differently.
    # Reserve a slot for the strongest challenge and a revision when available.
    anchors = [pool[representatives[i]] for i in ranked[:k]]
    events = {row.event for row in anchors}
    ordered = [row for row in anchors[:1]]
    for role in ("challenge", "revision"):
        linked = [r for r in pool.values() if r.role == role and r.event in events]
        if linked:
            ordered.append(min(linked, key=lambda row: priority(row.key)))
    ordered.extend(pool[representatives[i]] for i in ranked)
    selected = {}
    missing = []
    for row in ordered:
        identity = row.event, row.fact, row.role
        if len(selected) == k:
            break
        if identity in selected:
            continue
        selected[identity] = row
        if row.neighbor:
            other = pool.get(row.neighbor)
            if other and other.role == "context" and _same_release(row, other):
                context = other.event, other.fact, other.role
                if context in selected or len(selected) < k:
                    selected[context] = other
                    continue
            missing.append(row.key)
    return Selection(
        tuple(_cite(r, query.as_of) for r in selected.values()),
        len(pool),
        len(semantic),
        tuple(missing),
    )
