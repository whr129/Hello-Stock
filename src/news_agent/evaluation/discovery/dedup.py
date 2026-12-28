"""Compare candidate retrieval and commitment matching on reviewed, frozen packets."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from math import ceil
from statistics import median
from time import perf_counter_ns
from typing import Literal

from sqlalchemy import Connection, text

from news_agent.discovery.dedup import Match, Record, match, postgres_match_sync
from news_agent.ingestion.dedupe import normalize_title


@dataclass(frozen=True)
class Packet:
    """One incoming passage and the eligible canonical anchors as of its arrival."""

    incoming: Record
    history: tuple[Record, ...]


@dataclass(frozen=True)
class Label:
    """A reviewer identifies at most one prior commitment in the packet."""

    query: str
    relation: Literal["copy", "same", "update", "conflict", "distinct", "unresolved"]
    prior: str | None = None
    direct: bool = False


def _validate(packet: Packet, label: Label) -> None:
    new, history = packet.incoming, packet.history
    anchors = {r.key: r for r in history}
    if not 1 <= len(history) <= 500 or len(anchors) != len(history) or new.key in anchors:
        raise ValueError("Expected 1–500 unique prior anchors and a separate query")
    if any(
        not row.permitted
        or row.known_at > new.known_at
        or not row.text.strip()
        or normalize_title(row.text) == normalize_title(row.title)
        for row in (new, *history)
    ):
        raise ValueError("Expected only admitted passages known by the query cutoff")
    if any(
        row.vector is not None and row.embedded_at is not None and row.embedded_at < row.known_at
        for row in (new, *history)
    ):
        raise ValueError("A vector cannot predate its passage")
    if type(label.direct) is not bool:
        raise ValueError("Expected a reviewed direct-match flag")
    if label.relation in ("distinct", "unresolved"):
        if label.prior is not None or label.direct:
            raise ValueError("No anchor can be asserted for a negative or unresolved query")
    elif label.relation not in ("copy", "same", "update", "conflict") or label.prior not in anchors:
        raise ValueError("Unknown relationship or missing labelled anchor")
    else:
        # Freeze retrieval eligibility independently of the decision rules.
        # A disagreement on period, action or buyer can still lose an exact pair.
        prior = anchors[label.prior]
        scoped_order = (
            new.order_id is not None
            and new.order_id == prior.order_id
            and (new.order_scope or new.issuer_id) == (prior.order_scope or prior.issuer_id)
        )
        same_body = (
            new.complete
            and prior.complete
            and normalize_title(new.text) == normalize_title(prior.text)
        )
        if label.direct != (scoped_order or same_body):
            raise ValueError("Review inconsistent direct-match label")


@dataclass(frozen=True)
class _Trial:
    label: Label
    result: Match
    ms: float

    @property
    def correct(self) -> bool:
        return self.label.prior is not None and self.label.prior == self.result.key


def _metrics(rows: list[_Trial]) -> dict:
    positives = [r for r in rows if r.label.prior is not None]
    retrieval = [r for r in positives if not r.label.direct]
    hits = sum(r.label.prior in r.result.candidates for r in retrieval)
    links = sum(r.result.key is not None for r in rows)
    correct = sum(r.correct for r in rows)
    updates = [r for r in rows if r.label.relation == "update"]
    unresolved = [r for r in rows if r.label.relation == "unresolved"]
    distinct = [r for r in rows if r.label.relation == "distinct"]
    durations = sorted(r.ms for r in rows)
    return {
        "queries": len(rows),
        "candidate_queries": len(retrieval),
        "candidate_hits": hits,
        "candidate_recall": hits / len(retrieval) if retrieval else None,
        "labelled_links": len(positives),
        "predicted_links": links,
        "correct_links": correct,
        "merge_precision": correct / links if links else None,
        "merge_recall": correct / len(positives) if positives else None,
        "false_merges": links - correct,
        "missed_duplicates": len(positives) - correct,
        "abstentions": sum(r.result.kind == "unresolved" for r in rows),
        "distinct_queries": len(distinct),
        "distinct_links": sum(r.result.key is not None for r in distinct),
        "unresolved_queries": len(unresolved),
        "unresolved_links": sum(r.result.key is not None for r in unresolved),
        "wrong_anchors": sum(r.result.key is not None and not r.correct for r in positives),
        "origin_errors": sum(
            r.correct and {r.label.relation, r.result.kind} == {"copy", "same"} for r in rows
        ),
        "updates": len(updates),
        "missed_updates": sum(not r.correct or r.result.kind != "update" for r in updates),
        "relationship_errors": sum(
            r.label.relation != r.result.kind or r.label.prior != r.result.key for r in rows
        ),
        "fallbacks": sum(r.result.fallback for r in rows),
        "median_ms": median(durations) if durations else None,
        "p95_ms": durations[ceil(0.95 * len(rows)) - 1] if durations else None,
    }


def compare(
    packets: Sequence[Packet],
    labels: Sequence[Label],
    *,
    dataset: Literal["synthetic", "development", "holdout"],
    conn: Connection | None = None,
    k: int = 10,
) -> dict:
    """Score all arms on the same packets. Only synthetic controls may use Python search."""
    if (
        dataset not in ("synthetic", "development", "holdout")
        or type(k) is not int
        or not 1 <= k <= 100
    ):
        raise ValueError("Invalid dataset or shortlist size")
    if conn is None and dataset != "synthetic":
        raise ValueError("Real comparisons require PostgreSQL")
    if conn is not None and conn.scalar(text("SHOW transaction_read_only")) != "on":
        raise ValueError("Read-only transaction required")
    reviewed = {label.query: label for label in labels}
    queries = {p.incoming.key for p in packets}
    if (
        not queries
        or len(queries) != len(packets)
        or len(reviewed) != len(labels)
        or queries != reviewed.keys()
    ):
        raise ValueError("Require one unique label per query and no extras")
    for p in packets:
        _validate(p, reviewed[p.incoming.key])

    matcher = match if conn is None else partial(postgres_match_sync, conn)
    trials = {arm: [] for arm in "ABCD"}
    for p in packets:
        for arm, rows in trials.items():
            start = perf_counter_ns()
            result = matcher(p.incoming, list(p.history), mode=arm, limit=k)
            rows.append(_Trial(reviewed[p.incoming.key], result, (perf_counter_ns() - start) / 1e6))

    # Compare all four methods on the same vector-availability subsets. Even
    # one missing anchor vector can hide a miss despite D using other vectors.
    gaps = {
        p.incoming.key
        for p in packets
        if any(
            not r.usable_vector(p.incoming.model, p.incoming.known_at)
            for r in (p.incoming, *p.history)
        )
    }
    fallback = {r.label.query for r in trials["D"] if r.result.fallback}
    return {
        "dataset": dataset,
        "backend": "python" if conn is None else "postgresql",
        "k": k,
        "status": "diagnostic_only",
        "arms": {arm: _metrics(rows) for arm, rows in trials.items()},
        "complete_vectors": {
            arm: _metrics([r for r in rows if r.label.query not in gaps])
            for arm, rows in trials.items()
        },
        "hybrid_fallback": {
            arm: _metrics([r for r in rows if r.label.query in fallback])
            for arm, rows in trials.items()
        },
        "vector_gaps": {
            arm: _metrics([r for r in rows if r.label.query in gaps])
            for arm, rows in trials.items()
        },
    }
