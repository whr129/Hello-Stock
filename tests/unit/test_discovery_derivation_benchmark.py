"""Frozen synthetic same-commitment pairs. No holdout, feeds or provider calls."""

import os
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from statistics import median
from time import perf_counter_ns

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from news_agent.discovery.dedup import Match, Record, match, postgres_match_sync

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
REPRINT = replace(BASE, key="reprint", known_at=NOW + timedelta(days=1))
ORDER = replace(BASE, order_id="AW-1")
COPY = replace(REPRINT, order_id="AW-1")
#: id, prior, new, same commitment, exact (omit from candidate recall)
PAIRS = (
    ("copy", BASE, REPRINT, True, True),
    ("wire", BASE, replace(REPRINT, title="Wire service"), True, True),
    ("amend", ORDER, replace(COPY, action="correction", text="Amended price"), True, True),
    ("cancel", ORDER, replace(COPY, action="cancellation", text="Project cancelled"), True, True),
    ("text", BASE, replace(REPRINT, text="Analyzer orders", vector=None), True, False),
    ("vector", BASE, replace(REPRINT, text="Tester bookings", origin_id="wire"), True, False),
    ("both", BASE, replace(REPRINT, text="Production orders", origin_id="buyer"), True, False),
    ("different order", ORDER, replace(COPY, order_id="AW-2"), False, False),
    (
        "unrelated",
        BASE,
        replace(REPRINT, text="Medical supplies", product="IV", vector=Y),
        False,
        False,
    ),
    ("buyer", BASE, replace(REPRINT, text="Analyzer orders", buyer="B"), False, False),
    ("period", BASE, replace(REPRINT, text="Analyzer orders", period="Q2"), False, False),
    (
        "opposite",
        BASE,
        replace(REPRINT, text="Postponed", action="delay", commitment_id=None),
        False,
        False,
    ),
    ("no proof", BASE, replace(REPRINT, text="Analyzer orders", commitment_id=None), False, False),
    (
        "prefix",
        replace(BASE, complete=False),
        replace(REPRINT, complete=False, commitment_id=None),
        False,
        False,
    ),
)


def _benchmark(matcher: Callable[..., Match]) -> None:
    distractors = [
        replace(BASE, key=f"other{i}", buyer=str(i), text="Unrelated imports", vector=Y)
        for i in range(12)
    ]
    expected = {"A": (4, 0, 3, 0), "B": (6, 0, 1, 2), "C": (6, 0, 1, 2), "D": (7, 0, 0, 3)}
    for mode in "ABCD":
        tp = fp = hit = miss = fallback = 0
        times = []
        for label, prior, incoming, same, direct in PAIRS:
            start = perf_counter_ns()
            result = matcher(incoming, [prior, *distractors], mode=mode)
            times.append((perf_counter_ns() - start) / 1e6)
            assert result.key in (None, prior.key), label
            linked = result.key is not None
            tp += linked and same
            fp += linked and not same
            miss += not linked and same
            hit += same and not direct and prior.key in result.candidates
            fallback += result.fallback
            if mode == "D":
                assert linked is same, label
                if label in {"amend", "cancel"}:
                    assert result.kind == "update"
        print(
            mode,
            "tp fp fn recall_hits vector_gaps p50_ms p95_ms",
            tp,
            fp,
            miss,
            hit,
            fallback,
            median(times),
            max(times),
        )
        assert (tp, fp, miss, hit) == expected[mode]


def test_synthetic_dedup_benchmark() -> None:
    _benchmark(match)


@pytest.mark.skipif(not os.getenv("NEWS_AGENT_TEST_DATABASE_URL"), reason="Disposable PG required")
async def test_synthetic_dedup_benchmark_pgvector() -> None:
    url = make_url(os.environ["NEWS_AGENT_TEST_DATABASE_URL"])
    assert url.database == "news_agent_alert_tests" and url.host in ("localhost", "127.0.0.1")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            await conn.run_sync(lambda sync: _benchmark(partial(postgres_match_sync, sync)))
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
