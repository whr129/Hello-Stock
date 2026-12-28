"""Frozen synthetic same-commitment pairs. No holdout, feeds or provider calls."""

import json
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from news_agent.discovery.dedup import Record, match
from news_agent.evaluation.discovery.dedup import Label, Packet, compare

NOW = datetime(2026, 5, 10, 12, tzinfo=UTC)
X, Y = (1.0, 0.0) + (0.0,) * 1534, (0.0, 1.0) + (0.0,) * 1534
BASE = Record(
    "issuer",
    "Optical analyzer production orders",
    "S",
    "analyzer",
    "Q1",
    "order",
    NOW,
    title="Issuer announces orders",
    buyer="A",
    commitment_id="plant-west",
    origin_id="S",
    vector=X,
    model="fixture",
    embedded_at=NOW,
)
ARRIVAL = NOW + timedelta(days=1)
REPRINT = replace(BASE, key="reprint", known_at=ARRIVAL, embedded_at=ARRIVAL)
ORDER = replace(BASE, order_id="AW-1")
COPY = replace(REPRINT, order_id="AW-1")
#: id, prior, incoming. Label these separately from the observed evidence.
PAIRS = (
    ("q01", BASE, REPRINT),
    ("q02", BASE, replace(REPRINT, title="Wire service")),
    ("q03", ORDER, replace(COPY, action="correction", text="Amended price")),
    ("q04", ORDER, replace(COPY, action="cancellation", text="Project cancelled")),
    ("q05", BASE, replace(REPRINT, text="Analyzer orders", vector=None)),
    ("q06", BASE, replace(REPRINT, text="Tester bookings", origin_id="wire")),
    ("q07", BASE, replace(REPRINT, text="Production orders", origin_id="buyer")),
    ("q08", ORDER, replace(COPY, order_id="AW-2")),
    (
        "q09",
        BASE,
        replace(REPRINT, text="Medical supplies", product="IV", vector=Y),
    ),
    ("q10", BASE, replace(REPRINT, text="Analyzer orders", buyer="B")),
    ("q11", BASE, replace(REPRINT, text="Analyzer orders", period="Q2")),
    (
        "q12",
        BASE,
        replace(REPRINT, text="Postponed", action="delay", commitment_id=None),
    ),
    ("q13", BASE, replace(REPRINT, text="Analyzer orders", commitment_id=None)),
    (
        "q14",
        replace(BASE, complete=False),
        replace(REPRINT, complete=False, commitment_id=None),
    ),
)


LABELS = (
    Label("q01", "copy", "issuer", direct=True),
    Label("q02", "copy", "issuer", direct=True),
    Label("q03", "update", "issuer", direct=True),
    Label("q04", "update", "issuer", direct=True),
    Label("q05", "copy", "issuer"),
    Label("q06", "same", "issuer"),
    Label("q07", "same", "issuer"),
    Label("q08", "distinct"),
    Label("q09", "distinct"),
    Label("q10", "distinct"),
    Label("q11", "distinct"),
    Label("q12", "unresolved"),
    Label("q13", "unresolved"),
    Label("q14", "unresolved"),
)


def _benchmark(conn: Connection | None = None) -> None:
    distractors = [
        replace(BASE, key=f"other{i}", buyer=str(i), text="Unrelated imports", vector=Y)
        for i in range(12)
    ]
    packets = [Packet(replace(new, key=name), (prior, *distractors)) for name, prior, new in PAIRS]
    report = compare(packets, LABELS[::-1], dataset="synthetic", conn=conn)
    assert report["status"] == "diagnostic_only" and report["k"] == 10
    assert report["backend"] == ("postgresql" if conn else "python")
    expected = {"A": (4, 0, 3, 0), "B": (6, 0, 1, 2), "C": (6, 0, 1, 2), "D": (7, 0, 0, 3)}
    for mode, result in report["arms"].items():
        print(report["backend"], mode, json.dumps(result, sort_keys=True))
        assert result["queries"] == 14 and result["labelled_links"] == 7
        assert result["candidate_queries"] == 3
        assert result["updates"] == 2 and result["missed_updates"] == 0
        assert result["distinct_queries"] == 4 and result["unresolved_queries"] == 3
        assert result["fallbacks"] == int(mode in "CD")
        assert (
            result["correct_links"],
            result["false_merges"],
            result["missed_duplicates"],
            result["candidate_hits"],
        ) == expected[mode]
    assert report["arms"]["D"]["relationship_errors"] == 0
    assert report["vector_gaps"]["C"]["missed_duplicates"] == 1
    assert report["vector_gaps"]["D"]["candidate_hits"] == 1
    assert report["complete_vectors"]["D"]["candidate_queries"] == 2
    assert report["hybrid_fallback"]["B"]["candidate_hits"] == 1
    assert BASE.text not in json.dumps(report) and "plant-west" not in json.dumps(report)
    _adverse_controls(conn)
    _clock_and_stratum_controls(conn)


def _clock_and_stratum_controls(conn: Connection | None) -> None:
    # A vector cannot predate the passage it represents on either side of q06.
    query = replace(REPRINT, key="q06", text="Tester bookings", origin_id="wire")
    label = Label(query.key, "same", BASE.key)
    for invalid in (
        Packet(query, (replace(BASE, embedded_at=NOW - timedelta(days=1)),)),
        Packet(replace(query, embedded_at=NOW), (BASE,)),
    ):
        with pytest.raises(ValueError, match="predate"):
            compare([invalid], [label], dataset="synthetic", conn=conn)

    # An extracted period error can block the link, but it must never
    # reclassify the scoped order or a complete verbatim copy as a search.
    withdrawn = replace(COPY, action="withdrawal", text="Withdrawn order AW-1", period="Q2")
    for packet, relation in (
        (Packet(withdrawn, (ORDER,)), "update"),
        (Packet(replace(REPRINT, text="  " + BASE.text.upper(), period="Q2"), (BASE,)), "copy"),
    ):
        label = Label(packet.incoming.key, relation, BASE.key, direct=True)
        report = compare([packet], [label], dataset="synthetic", conn=conn)
        for row in report["arms"].values():
            assert row["labelled_links"] == row["missed_duplicates"] == 1
            assert row["candidate_queries"] == 0 and row["candidate_recall"] is None
            assert row["missed_updates"] == int(relation == "update")


def _adverse_controls(conn: Connection | None) -> None:
    # Independent review can disagree with identifiers extracted into a packet.
    # Deliberately include a wrong link, a missing vector and a lost correction.
    prior = replace(BASE, key="prior", text="Other booking", buyer="B", vector=None)
    query = replace(REPRINT, text="Tester bookings", origin_id="wire")
    wrong = Packet(query, (BASE, prior))
    label = Label(query.key, "update", prior.key)
    result = compare([wrong], [label], dataset="synthetic", conn=conn, k=1)
    d = result["arms"]["D"]
    assert d["false_merges"] == d["wrong_anchors"] == d["missed_duplicates"] == 1
    assert d["candidate_hits"] == d["merge_precision"] == d["merge_recall"] == 0
    assert d["missed_updates"] == 1
    assert result["vector_gaps"]["D"]["queries"] == 1
    assert result["hybrid_fallback"]["D"]["queries"] == 0

    # Retrieval without sufficient identity proof must still miss end to end.
    ambiguous = Packet(replace(query, text="Analyzer orders", commitment_id=None), (BASE,))
    positive = Label(query.key, "same", BASE.key)
    report = compare([ambiguous], [positive], dataset="synthetic", conn=conn)
    d = report["arms"]["D"]
    assert d["candidate_recall"] == 1 and d["abstentions"] == 1
    assert d["merge_recall"] == 0 and d["merge_precision"] is None

    # Even a verbatim copy can be disputed. No linked unresolved item earns credit.
    packet = Packet(REPRINT, (BASE,))
    uncertain = Label(REPRINT.key, "unresolved")
    report = compare([packet], [uncertain], dataset="synthetic", conn=conn)
    for row in report["arms"].values():
        assert row["unresolved_links"] == row["false_merges"] == 1
        assert row["merge_recall"] is None and row["candidate_recall"] is None
    independent = replace(positive, direct=True)
    report = compare([packet], [independent], dataset="synthetic", conn=conn)
    assert report["arms"]["D"]["origin_errors"] == 1

    # Ambiguous direct anchors still count in the end-to-end denominator.
    collision = Packet(REPRINT, (BASE, replace(BASE, key="another")))
    report = compare([collision], [independent], dataset="synthetic", conn=conn)
    d = report["arms"]["D"]
    assert d["abstentions"] == 1 and d["candidate_queries"] == 0 and d["merge_recall"] == 0


def test_require_separate_complete_labels_and_known_permitted_anchors() -> None:
    packet = Packet(REPRINT, (BASE,))
    label = Label(REPRINT.key, "copy", BASE.key, direct=True)
    for packets, labels in [
        ([], []),
        ([packet], []),
        ([packet, packet], [label]),
        ([packet], [label, label]),
        ([packet], [replace(label, prior="missing")]),
        ([packet], [replace(label, query="other")]),
        ([packet], [replace(label, relation="distinct")]),
        ([packet], [replace(label, direct=False)]),
        ([Packet(replace(COPY, order_scope="other", text="Booked"), (ORDER,))], [label]),
        ([Packet(replace(REPRINT, complete=False), (BASE,))], [label]),
        ([replace(packet, history=(BASE, BASE))], [label]),
        ([replace(packet, history=(REPRINT,))], [label]),
        ([replace(packet, history=(replace(BASE, permitted=False),))], [label]),
        ([replace(packet, incoming=replace(REPRINT, permitted=False))], [label]),
        ([replace(packet, incoming=replace(REPRINT, text=REPRINT.title))], [label]),
        ([replace(packet, history=(replace(BASE, known_at=NOW + timedelta(days=2)),))], [label]),
    ]:
        with pytest.raises(ValueError):
            compare(packets, labels, dataset="synthetic")
    with pytest.raises(ValueError, match="PostgreSQL"):
        compare([packet], [label], dataset="holdout")
    with pytest.raises(ValueError, match="shortlist"):
        compare([packet], [label], dataset="synthetic", k=True)


def test_synthetic_dedup_benchmark() -> None:
    _benchmark()


@pytest.mark.skipif(not os.getenv("NEWS_AGENT_TEST_DATABASE_URL"), reason="Disposable PG required")
async def test_synthetic_dedup_benchmark_pgvector() -> None:
    url = make_url(os.environ["NEWS_AGENT_TEST_DATABASE_URL"])
    assert url.database == "news_agent_alert_tests" and url.host in ("localhost", "127.0.0.1")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            with pytest.raises(ValueError, match="Read-only"):
                await conn.run_sync(_benchmark)
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.run_sync(_benchmark)
    finally:
        await engine.dispose()


def test_stable_shortlist_and_privacy_fallback() -> None:
    probe = replace(REPRINT, text="Tester bookings", origin_id="wire")
    others = [replace(BASE, key=f"other{i}", buyer=str(i), vector=Y) for i in range(12)]
    corpus = [*others, BASE, replace(BASE, key="denied", permitted=False)]
    actual = match(probe, corpus)
    assert len(actual.candidates) == 10 and actual.key == BASE.key == actual.candidates[0]
    assert actual == match(probe, list(reversed(corpus)))
    assert "denied" not in actual.candidates
    assert match(replace(probe, permitted=False), [BASE]).reason == "access"
    assert not match(replace(REPRINT, title=REPRINT.text), [BASE]).key
    for historical in (
        replace(BASE, vector=(float("nan"),) * 1536),
        replace(BASE, vector=None),
        replace(BASE, vector_permitted=False),
        replace(BASE, vector=(0.0,) * 1536),
        replace(BASE, embedded_at=probe.known_at + timedelta(seconds=1)),
        replace(BASE, model="incompatible"),
    ):
        held = match(probe, [historical])
        assert held.fallback and not held.key
    assert not match(probe, [replace(BASE, known_at=probe.known_at + timedelta(seconds=1))]).key


def test_exact_identity_and_disputed_quantity() -> None:
    from decimal import Decimal

    old = replace(ORDER, amount=Decimal(1), unit="USD")
    disputed = replace(COPY, amount=Decimal(2), unit="USD")
    assert match(disputed, [old]).kind == "conflict"
    assert match(replace(disputed, action="correction"), [old]).kind == "update"
    assert match(replace(disputed, order_id="other"), [old]).kind == "distinct"
    assert match(replace(disputed, order_scope="other"), [old]).kind == "unresolved"
    assert match(replace(COPY, negated=True), [old]).kind == "conflict"
    assert not match(disputed, [old, replace(old, key="duplicate")]).key
    assert match(replace(COPY, issuer_id="A", order_scope="S"), [old]).key == old.key
