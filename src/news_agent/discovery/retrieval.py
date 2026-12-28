"""Offline P1 passage comparison over frozen, already grouped evidence.

The caller supplies current permission decisions, exact passage references (key),
reviewed event/fact IDs, and complete quotations. Ranking never derives a
relationship, changes a grouping or authorizes a read. No provider or DB calls.
"""

import json
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass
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
    independently of whether the replacement can be quoted. Set superseded_by
    only for the reviewed replacement passage key. A neighbor names a reviewed
    adjacent citation, e.g. the comparison total in the same release.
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
    superseded_by: str | None = None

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

    @property
    def identity(self) -> tuple[str, str, Role]:
        return self.event, self.fact, self.role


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
    opposition_incomplete: bool = False
    truncated: bool = False

    def packet(self) -> bytes:
        """Exact offline input, including attribution and gaps but no private links."""
        return json.dumps(
            {
                "passages": [asdict(row) for row in self.passages],
                "missing_context": self.missing_context,
                "opposition_incomplete": self.opposition_incomplete,
                "truncated": self.truncated,
            },
            default=datetime.isoformat,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")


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
    rows: Sequence[Evidence],
    query: Query,
    *,
    method: Method,
    k: int = 5,
    max_bytes: int | None = None,
) -> Selection:
    """Apply identical safety, context and challenge handling to every search arm.

    Vector-only abstains without comparable vectors. Hybrid retains exact text.
    The limit includes neighboring context and opposing passages. An empty set
    of challenges means none found in scope, never confirmation. max_bytes
    caps the serialized evidence packet, including warnings and citations.
    """
    if method not in ("lexical", "vector", "hybrid") or not 1 <= k <= 50:
        raise ValueError("Invalid retrieval policy")
    if max_bytes is not None and (
        type(max_bytes) is not int or max_bytes < len(Selection((), 0, 0, ()).packet())
    ):
        raise ValueError("Byte limit must fit the empty evidence packet")
    if query.as_of.utcoffset() is None or (query.start and query.start.utcoffset() is None):
        raise ValueError("Time zone required")
    terms = _terms(query.text)
    if not terms or (query.start and query.start > query.as_of):
        raise ValueError("Invalid query")
    history = [
        row
        for row in _authorized(rows, query.as_of).values()
        if (query.issuer is None or row.issuer_id == query.issuer)
        and (query.source_type is None or row.source_type == query.source_type)
    ]
    # An older order can establish the family of a withdrawal in this window.
    # Only in-window evidence may score, supply context or be quoted.
    family = {r.event for r in history if r.action == query.family}
    scope = [r for r in history if query.start is None or query.start <= r.published_at]
    pool = {
        row.key: row
        for row in scope
        if (row.superseded_at is None or row.superseded_at > query.as_of)
        and (
            query.family is None
            or row.action == query.family
            or (row.role in ("revision", "challenge") and row.event in family)
        )
    }
    origins = defaultdict(set)
    lexical, semantic = {}, {}
    embedding = query.vector if method != "lexical" and valid_embedding(query.vector) else None

    def score(key: str, row: Evidence) -> None:
        if method != "vector":
            lexical[key] = max(lexical.get(key, 0), len(terms & _terms(row.text)))
        if embedding and row.usable_vector(query.model, query.as_of):
            cosine = sum(a * b for a, b in zip(embedding, row.vector, strict=True)) / (
                hypot(*embedding) * hypot(*row.vector)
            )
            semantic[key] = max(semantic.get(key, 0), cosine)

    for key, row in pool.items():
        if row.origin_id:
            origins[row.identity].add(row.origin_id)
        score(key, row)

    # A terse withdrawal can inherit a match only through a reviewed link.
    # An event can contain unrelated revisions from several parties.
    for row in scope:
        successor = pool.get(row.superseded_by) if row.superseded_by else None
        if (
            successor
            and successor.role == "revision"
            and successor.event == row.event
            and row.superseded_at is not None
            and row.superseded_at <= query.as_of
            and (query.family is None or row.action == query.family)
        ):
            score(successor.key, row)

    def priority(key: str) -> tuple:
        row = pool[key]
        return (
            row.period != query.period,
            not row.direct,
            -len(origins[row.identity]),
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
            identity = pool[key].identity
            if channel[key] <= 0 or identity in seen:
                continue
            seen.add(identity)
            scores[identity] += 1 / (60 + len(seen))
            representatives[identity] = min(representatives.get(identity, key), key, key=priority)
    ranked = sorted(representatives, key=lambda i: (-scores[i], priority(representatives[i])))
    # Search linked opposition separately, even if it shares no query terms.
    anchors = [pool[representatives[i]] for i in ranked[:k]]
    events = {row.event for row in anchors}
    lead = anchors[0].key if anchors else None
    linked = sorted(
        (r for r in pool.values() if r.role in ("revision", "challenge") and r.event in events),
        key=lambda r: (r.key != lead, priority(r.key)),
    )
    return _bounded_selection(
        pool,
        anchors,
        linked,
        cutoff=query.as_of,
        vectors=len(semantic),
        truncated=len(ranked) > k,
        k=k,
        max_bytes=max_bytes,
    )


def _bounded_selection(
    pool: dict[str, Evidence],
    anchors: list[Evidence],
    linked: list[Evidence],
    *,
    cutoff: datetime,
    vectors: int,
    truncated: bool,
    k: int,
    max_bytes: int | None,
) -> Selection:
    # Retain revisions first, then the lead hit, then other opposition.
    required = {row.identity for row in linked}
    revisions = [r for r in linked if r.role == "revision"]
    challenges = [r for r in linked if r.role == "challenge"]
    priority = [*revisions, *anchors[:1], *challenges]

    # Display context beside its parent, but never spend a reserved slot
    # on a neighbor. An equivalent fact is not the exact linked citation.
    ordered = {}
    neighbors = {}
    for row in [*priority, *anchors[1:]]:
        if row.identity in ordered:
            continue
        ordered[row.identity] = row
        other = pool.get(row.neighbor) if row.neighbor else None
        if other and other.role == "context" and _same_release(row, other):
            ordered.setdefault(other.identity, other)
            neighbors[row.key] = other.key

    reserved = dict.fromkeys(row.identity for row in priority)
    keep = list(reserved | ordered)[:k]
    while True:
        kept = set(keep)
        passages = tuple(_cite(r, cutoff) for i, r in ordered.items() if i in kept)
        keys = {r.key for r in passages}
        selected = Selection(
            passages,
            len(pool),
            vectors,
            missing_context=tuple(
                r.key for r in passages if pool[r.key].neighbor and neighbors.get(r.key) not in keys
            ),
            opposition_incomplete=not required <= kept,
            truncated=truncated or len(kept) < len(ordered),
        )
        if max_bytes is None or len(selected.packet()) <= max_bytes:
            return selected
        keep.pop()
