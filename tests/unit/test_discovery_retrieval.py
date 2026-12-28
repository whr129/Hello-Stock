"""Paired synthetic P1 development cases. Unit vectors are authored, never learned."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from news_agent.discovery.retrieval import Evidence, Query, exact, select_passages

PIN = datetime(2026, 5, 8, tzinfo=UTC)
BEFORE = PIN - timedelta(days=1)
AFTER = PIN + timedelta(days=1)


def axis(n: int) -> tuple[float, ...]:
    return (0.0,) * n + (1.0,) + (0.0,) * (1535 - n)


def passage(ref: str, text: str, n: int, **changes) -> Evidence:
    return replace(
        Evidence(
            key=ref,
            text=text,
            issuer_id="S",
            product="equipment",
            period="Q1",
            action="order",
            origin_id="S",
            known_at=PIN,
            published_at=BEFORE,
            event=ref,
            fact=ref,
            release=ref,
            revision=1,
            publisher="S investor relations",
            source_type="release",
            vector=axis(n),
            model="fixture",
            embedded_at=PIN,
        ),
        **changes,
    )


RAMP = passage(
    "end", "CFO: Qualification moved into serial manufacturing in Q1.", 0, release="transcript"
)
AMOUNT = passage(
    "order", "CFO: AX-7 orders reached $350m in Q1, subject to acceptance.", 1, neighbor="total"
)
TOTAL = passage(
    "total",
    "Q1 orders totaled $710m across all products.",
    1,
    role="context",
    event="order",
    release="order",
)
DENIAL = passage(
    "denial",
    "Customer: We have not accepted any deliveries.",
    8,
    role="challenge",
    event="order",
    issuer_id="B",
    publisher="Buyer",
    origin_id="B",
)
OLD = passage("old", "FX backlog reached €2bn.", 2, superseded_at=AFTER)
REVISED = passage(
    "new",
    "FX backlog corrected to €2m.",
    2,
    role="revision",
    known_at=AFTER,
    published_at=AFTER,
    embedded_at=AFTER,
    release="old",
    revision=2,
    event="old",
)
PART = passage("part", "AX-71 shipped 350 units.", 1, action="shipment", vector=None)
GRID = passage("grid", "Transformer accepted for energization.", 3)
LATE = passage(
    "hold", "Buyer: Site opening postponed pending permits.", 8, role="challenge", event="grid"
)
PRIVATE = replace(RAMP, key="private", permitted=False)
FUTURE = replace(RAMP, key="future", known_at=AFTER + timedelta(days=1))
DENIED = passage("hv", "HV-K bookings increased 3.5%.", 4, vector_permitted=False)
ROWS = (
    RAMP,
    AMOUNT,
    TOTAL,
    DENIAL,
    OLD,
    REVISED,
    PART,
    GRID,
    LATE,
    PRIVATE,
    FUTURE,
    DENIED,
    passage("other", "AX-70 orders reached $350bn.", 1),
    passage("wire", AMOUNT.text, 1, event="order", fact="order", direct=False),
    *(
        passage(
            f"opening{i}",
            "Production ramp outlook and disclaimer.",
            8,
            release="transcript",
            direct=False,
        )
        for i in range(7)
    ),
    *(passage(f"noise{i}", f"AX-{i} orders included €350m.", 1, direct=False) for i in range(6)),
)


def q(text: str, n: int, cutoff: datetime = PIN) -> Query:
    return Query(text, cutoff, "fixture", axis(n))


CASES = (
    (q("production ramp", 0), {"end"}),
    (q("AX-7 orders $350m", 1), {"order", "total", "denial"}),
    (q("FX backlog", 2), {"old"}),
    (q("FX backlog", 2, AFTER), {"new"}),
    (q("AX-71", 1), {"part"}),
    (q("grid commissioning", 3), {"grid", "hold"}),
    (q("HV-K 3.5%", 4), {"hv"}),
    (q("transformer", 3), {"grid", "hold"}),
)


def test_matched_top_five() -> None:
    """Count exact gold citations and queries with at least one hit, at equal k."""
    assert len(ROWS) == 27 and len(CASES) == 8
    total = sum(len(gold) for _, gold in CASES)
    assert total == 12
    expected = {
        "lexical": (6, 9, 6, 2, 16, 192, 0),
        "vector": (6, 10, 6, 3, 17, 192, 176),
        "hybrid": (8, 12, 8, 3, 22, 192, 176),
    }
    for method in ("lexical", "vector", "hybrid"):
        hits = found = challenges = returned = candidates = vectors = complete = 0
        for query, gold in CASES:
            result = select_passages(ROWS, query, method=method)
            keys = {row.key for row in result.passages}
            assert result.candidates == 24
            assert len(keys) == len(result.passages) <= 5
            assert keys.isdisjoint({"private", "future", "wire"})
            assert keys.isdisjoint({"old"} if query.as_of == AFTER else {"new"})
            hits += bool(gold & keys)
            complete += gold <= keys
            found += len(gold & keys)
            challenges += len(gold & keys & {"denial", "hold"})
            returned += len(keys)
            candidates += result.candidates
            vectors += result.vectors
        print(
            f"{method}: hit@5={hits}/{len(CASES)}, recall@5={found}/{total}, "
            f"complete={complete}, challenges={challenges}/3, returned={returned}, "
            f"candidates={candidates}, vectors={vectors}"
        )
        assert (hits, found, complete, challenges, returned, candidates, vectors) == expected[
            method
        ]


def test_context_and_contrary_are_bounded_and_verbatim() -> None:
    query = q("AX-7 orders $350m", 1)
    result = select_passages(ROWS, query, method="hybrid")
    assert [p.text for p in result.passages[:3]] == [AMOUNT.text, TOTAL.text, DENIAL.text]
    assert not result.missing_context
    for unavailable in (
        replace(TOTAL, permitted=False),
        replace(TOTAL, known_at=AFTER),
        replace(TOTAL, period="Q2"),
        replace(TOTAL, revision=2),
    ):
        limited = select_passages((AMOUNT, unavailable), query, method="lexical", k=2)
        assert limited.missing_context == ("order",)
    limited = select_passages(ROWS, query, method="lexical", k=1)
    assert limited.missing_context == ("order",)


def test_exact_reference_never_substitutes_and_access_is_current() -> None:
    assert not exact(ROWS, "old", as_of=PIN).superseded
    assert exact(ROWS, "old", as_of=AFTER).superseded
    assert exact(ROWS, "old", as_of=AFTER).text == OLD.text
    assert exact(ROWS, "new", as_of=PIN) is None
    revoked = (replace(OLD, permitted=False), REVISED)
    assert exact(revoked, "old", as_of=PIN) is None
    assert exact(revoked, "old", as_of=AFTER) is None
    blocked = (OLD, replace(REVISED, permitted=False))
    assert not select_passages(blocked, q("FX backlog", 2, AFTER), method="hybrid").passages


@pytest.mark.parametrize(
    "changes",
    [
        {"embedded_at": AFTER},
        {"vector": None},
        {"vector": (1.0,)},
        {"model": "other"},
        {"vector_permitted": False},
    ],
)
def test_missing_vectors_preserve_exact_search(changes) -> None:
    rows = (replace(RAMP, **changes),)
    query = q("manufacturing", 0)
    assert not select_passages(rows, query, method="vector").passages
    lexical = select_passages(rows, query, method="lexical")
    assert lexical.passages[0].text == RAMP.text and lexical.vectors == 0
    assert select_passages(rows, query, method="hybrid") == lexical


def test_filters_ties_and_reprints() -> None:
    query = replace(
        q("AX-7 orders $350m", 1),
        issuer="S",
        start=BEFORE,
        family="order",
        source_type="release",
        period="Q1",
    )
    rows = (
        AMOUNT,
        DENIAL,
        TOTAL,
        replace(AMOUNT, key="repeat", direct=False),
        replace(AMOUNT, key="wire", source_type="blog"),
        replace(AMOUNT, key="late", published_at=AFTER),
        replace(AMOUNT, key="archive", published_at=BEFORE - timedelta(days=1)),
        replace(AMOUNT, key="shipment", action="shipment"),
        replace(AMOUNT, key="clipped", complete=False),
    )
    result = select_passages(rows, query, method="hybrid")
    assert result.candidates == 3 and result.vectors == 3
    assert [row.key for row in result.passages] == ["order", "total"]
    assert select_passages(rows[::-1], query, method="hybrid") == result
    with pytest.raises(ValueError):
        exact((AMOUNT, AMOUNT), "order", as_of=PIN)


def test_lexical_identity_period_and_independent_support() -> None:
    for term in ("$350", "$350bn", "€350m", "AX-71", "AX-70"):
        assert not select_passages((AMOUNT,), q(term, 1), method="lexical").passages
    same = replace(AMOUNT, key="second", origin_id="another", direct=False)
    old = passage("a", "Q4 AX-7 deal announced.", 1, period="Q4")
    unrelated = passage("b", "Q1 AX-7 deal announced.", 1)
    rows = (old, unrelated, AMOUNT, same)
    query = replace(q("AX-7", 1), period="Q1")
    selected = select_passages(rows, query, method="lexical")
    assert [p.key for p in selected.passages] == ["order", "b", "a"]
