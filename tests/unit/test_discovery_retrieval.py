"""Paired synthetic P1 development cases. Unit vectors are authored, never learned."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from news_agent.discovery.retrieval import Evidence, Method, Query, exact, select_passages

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


WITHDRAWAL = replace(
    REVISED,
    key="withdrawn",
    fact="withdrawn",
    action="withdrawal",
    text="CFO: We withdraw this estimate.",
    vector=axis(8),
)
WITHDRAWN_ORDER = replace(OLD, superseded_by=WITHDRAWAL.key)
SUPPLIER = replace(
    RAMP,
    publisher="SIM-S Gauges",
    text="We supply inspection equipment. " + RAMP.text,
)
# Freeze grouping across methods and limits. The withdrawal drops the query
# terms and the buyer uses a different action from the order announcement.
PACK = (
    *(row for row in ROWS if row not in (RAMP, TOTAL, DENIAL, OLD, REVISED)),
    WITHDRAWN_ORDER,
    WITHDRAWAL,
    SUPPLIER,
    replace(TOTAL, permitted=False),
    replace(DENIAL, action="delay"),
)
TASKS = (
    (replace(q("FX backlog", 2, AFTER), family="order"), {"withdrawn"}),
    (replace(q("AX-7 orders $350m", 1), family="order"), {"order", "denial"}),
    (q("production ramp", 0), {"end"}),
)


@pytest.mark.parametrize(
    "budget,method,expected_hits,expected_bytes",
    [
        (768, "lexical", 3, [354, 658, 650]),
        (768, "vector", 4, [354, 658, 404]),
        (768, "hybrid", 4, [354, 658, 687]),
        (512, "lexical", 2, [354, 385, 366]),
        (512, "vector", 3, [354, 385, 404]),
        (512, "hybrid", 3, [354, 385, 403]),
    ],
)
def test_matched_byte_limits(
    budget: int, method: Method, expected_hits: int, expected_bytes: list[int]
) -> None:
    sizes = []
    hits = incomplete = 0
    for query, gold in TASKS:
        result = select_passages(PACK, query, method=method, max_bytes=budget)
        keys = {row.key for row in result.passages}
        assert keys.isdisjoint({"private", "future", "wire", "old", "total"})
        assert len(keys) == len(result.passages) <= 5
        assert result.missing_context == (("order",) if "order" in gold else ())
        assert result.opposition_incomplete == ("denial" in gold - keys)
        if "end" in keys:
            assert result.passages[0].publisher == SUPPLIER.publisher
        sizes.append(len(result.packet()))
        hits += len(keys & gold)
        incomplete += result.opposition_incomplete
    print(
        f"{budget} bytes, {method}: withdrawal, missing total, supplier = {sizes}, "
        f"citations={hits}/4, incomplete opposition={incomplete}/3"
    )
    assert hits == expected_hits
    assert sizes == expected_bytes and max(sizes) <= budget


def test_order_filter_preserves_withdrawal_without_reopening_restricted_history() -> None:
    query = TASKS[0][0]
    rows = (WITHDRAWN_ORDER, WITHDRAWAL)
    before = select_passages(rows, replace(query, as_of=PIN), method="hybrid")
    assert [p.key for p in before.passages] == ["old"]
    after = select_passages(rows, query, method="hybrid", k=1)
    assert [p.text for p in after.passages] == [WITHDRAWAL.text]
    assert WITHDRAWN_ORDER.text.encode() not in after.packet()
    assert exact(rows, "old", as_of=AFTER).superseded
    for restricted in (
        (replace(WITHDRAWN_ORDER, permitted=False), WITHDRAWAL),
        (WITHDRAWN_ORDER, replace(WITHDRAWAL, permitted=False)),
        (WITHDRAWN_ORDER, replace(WITHDRAWAL, complete=False)),
        (WITHDRAWN_ORDER, replace(WITHDRAWAL, known_at=AFTER + timedelta(days=1))),
        (WITHDRAWN_ORDER, replace(WITHDRAWAL, event="unrelated")),
    ):
        assert not select_passages(restricted, query, method="hybrid").passages


def test_opposition_before_context_and_explicit_gaps_at_both_limits() -> None:
    query = TASKS[1][0]
    denial = replace(DENIAL, action="delay")
    rows = (AMOUNT, TOTAL, denial)
    two = select_passages(rows, query, method="lexical", k=2)
    assert [p.key for p in two.passages] == ["order", "denial"]
    assert two.missing_context == ("order",) and not two.opposition_incomplete
    size = len(two.packet())
    assert select_passages(rows, query, method="lexical", max_bytes=size) == two
    tight = select_passages(rows, query, method="lexical", max_bytes=size - 1)
    packet = json.loads(tight.packet())
    assert packet["opposition_incomplete"] and packet["truncated"]
    assert packet["missing_context"] == ["order"]
    assert DENIAL.text.encode() not in tight.packet()

    revision = replace(WITHDRAWAL, event="order", known_at=PIN, published_at=PIN)
    corrected = select_passages((*rows, revision), query, method="lexical", k=1)
    assert [p.key for p in corrected.passages] == ["withdrawn"]
    assert corrected.opposition_incomplete and corrected.truncated
    empty = select_passages((*rows, revision), query, method="lexical", max_bytes=128)
    assert not empty.passages and empty.opposition_incomplete and empty.truncated
    assert len(empty.packet()) <= 128
    with pytest.raises(ValueError, match="Byte limit"):
        select_passages(rows, query, method="lexical", max_bytes=1)


def test_packet_counts_utf8_and_never_serializes_private_links() -> None:
    amount = replace(AMOUNT, text="AX-7 orders reached €350m.", neighbor="private-denominator")
    hidden = replace(TOTAL, key=amount.neighbor, permitted=False)
    challenge = replace(DENIAL, key="secret-denial", permitted=False)
    rows = (amount, hidden, challenge)
    query = TASKS[1][0]
    full = select_passages(rows, query, method="lexical")
    packet = full.packet()
    assert full.missing_context == ("order",) and not full.opposition_incomplete
    assert b"private-denominator" not in packet and b"secret-denial" not in packet
    assert b"$710m" not in packet and DENIAL.text.encode() not in packet
    assert amount.text.encode() in packet and len(packet) > len(packet.decode())
    tight = select_passages(rows, query, method="lexical", max_bytes=len(packet.decode()))
    assert not tight.passages and tight.truncated and not tight.missing_context


def test_earlier_order_establishes_family_without_becoming_an_in_window_hit() -> None:
    query = replace(TASKS[0][0], start=PIN, text="withdraw")
    rows = (WITHDRAWN_ORDER, WITHDRAWAL)
    direct = select_passages(rows, query, method="lexical")
    assert [p.key for p in direct.passages] == ["withdrawn"]
    assert direct.candidates == 1 and WITHDRAWN_ORDER.text.encode() not in direct.packet()
    historical = replace(query, text="FX backlog")
    assert not select_passages(rows, historical, method="hybrid").passages
    for unavailable in (
        replace(WITHDRAWN_ORDER, permitted=False),
        replace(WITHDRAWN_ORDER, known_at=AFTER + timedelta(days=1)),
        replace(WITHDRAWN_ORDER, published_at=AFTER + timedelta(days=1)),
        replace(WITHDRAWN_ORDER, complete=False),
    ):
        assert not select_passages((unavailable, WITHDRAWAL), query, method="lexical").passages


@pytest.mark.parametrize("method", ["lexical", "vector", "hybrid"])
def test_historical_hit_cannot_route_to_an_unrelated_same_event_revision(method: Method) -> None:
    buyer = replace(
        WITHDRAWAL,
        key="buyer",
        fact="delivery",
        release="shipping",
        publisher="Buyer",
        issuer_id="B",
        text="We withdraw this delivery date.",
    )
    query = TASKS[0][0]
    rows = (WITHDRAWN_ORDER, replace(WITHDRAWAL, permitted=False), buyer)
    result = select_passages(rows, query, method=method)
    assert not result.passages
    assert (
        b"withdrawn" not in result.packet() and WITHDRAWN_ORDER.text.encode() not in result.packet()
    )

    # With the actual revision available, another same-event revision can
    # accompany the match but cannot displace it under a one-passage limit.
    rows = (WITHDRAWN_ORDER, WITHDRAWAL, buyer)
    paired = select_passages(rows, query, method=method)
    assert [p.key for p in paired.passages] == ["withdrawn", "buyer"]
    limited = select_passages(rows, query, method=method, k=1)
    assert [p.key for p in limited.passages] == ["withdrawn"]
    assert limited.opposition_incomplete


def test_historical_match_requires_an_explicit_link_to_a_revision() -> None:
    query = replace(TASKS[0][0], family=None)
    for rows in (
        (OLD, WITHDRAWAL),
        (WITHDRAWN_ORDER, replace(WITHDRAWAL, role="challenge")),
        (WITHDRAWN_ORDER, replace(WITHDRAWAL, role="support")),
    ):
        assert not select_passages(rows, query, method="hybrid").passages
    before = select_passages(
        (WITHDRAWN_ORDER, WITHDRAWAL), replace(query, as_of=PIN), method="hybrid"
    )
    assert b"withdrawn" not in before.packet()
