"""A calendar month must not turn a disclosed correction into a forecast."""

import pytest

from news_agent.discovery.extraction import comparable_share, extract


@pytest.mark.parametrize("date", ["On May 12,", "12 May 2026:", "MAY 1, 2026 —", "In May 2026,"])
def test_dates_preserve_complete_citation_offsets(date):
    passage = f"{date} B withdrew optical orders of $12m in Q2 2026."
    body = "Intro. " + passage
    result = extract(body, product="optical")
    assert len(result) == 1 and result[0].action == "withdrawal"
    assert result[0].offset == 7 and result[0].excerpt == passage
    assert result[0].attributes["amount"] == "12000000"


@pytest.mark.parametrize(
    "text",
    [
        "B may receive optical orders in Q2 2026.",
        "On May 9, B may receive optical orders in Q2 2026.",
        "On May 9, B did not receive optical orders in Q2 2026.",
        "B hasn't received optical orders in Q2 2026.",
        "B didn’t receive optical orders in Q2 2026.",
        "On May 9, B received nonoptical orders in Q2 2026.",
    ],
)
def test_uncertain_or_unrelated_is_not_support(text):
    assert not extract(text, product="optical")


@pytest.mark.parametrize(
    "text",
    [
        "B received optical orders in Q2 2026\nSeparately, D reported a $850m acquisition.",
        "Results\nD received optical orders in Q2 2026.",
        "It is not true that\nB received optical orders in Q2 2026.",
        "B received optical orders in Q2 2026\nonly if the trial passed.",
    ],
)
def test_ambiguous_multiline_statement_is_held(text):
    assert not extract(text, product="optical")


def test_separate_terminated_statements_keep_correct_offsets():
    first = "B received optical orders in Q2 2026."
    next_line = "B withdrew optical orders in Q2 2026."
    body = first + "\r\n" + next_line
    rows = extract(body, product="optical")
    assert [row.excerpt for row in rows] == [first, next_line]
    assert rows[1].offset == body.index(next_line)


@pytest.mark.parametrize(
    "claim",
    [
        "denied receiving optical orders",
        "denies optical orders",
        "anticipates optical orders",
        "plans to receive optical orders",
        "will receive optical orders",
        "received optical orders subject to financing",
        "received conditional optical orders",
        "has yet to receive optical orders",
        "received optical orders pending approval",
    ],
)
def test_denials_and_plans_are_not_established_orders(claim):
    assert extract(f"B {claim} in Q2 2026.", product="optical") == []


@pytest.mark.parametrize(
    "quantity",
    [
        "C$12m",
        "-$12m",
        "−$12m",
        "A$12m",
        "CAD $12m",
        "HK$12m",
        "$12m CAD",
        "$2 trillion",
        "$20 to 30 million",
        "$20–30 million",
        "between $20 and 30 million",
        "up to $12m",
        "at least $12m",
        "about $12m",
        "approximately $12m",
        "over $12m",
        "nearly €12m",
        "$12 per unit",
        "$12m-$18m",
        "$1,200",
    ],
)
def test_unsupported_amount_keeps_disclosure_without_a_false_normalization(quantity):
    for verb, action in (("received", "order"), ("withdrew", "withdrawal")):
        text = f"B {verb} optical orders of {quantity} in Q2 2026."
        (row,) = extract(text, product="optical")
        assert row.excerpt == text and row.action == action
        assert row.attributes == {}


@pytest.mark.parametrize(
    "value, currency, amount",
    [
        ("$12", "USD", "12"),
        ("US$12m", "USD", "12000000"),
        ("USD 12 million", "USD", "12000000"),
        ("€1.5bn", "EUR", "1500000000.0"),
        ("EUR 12k", "EUR", "12000"),
    ],
)
def test_supported_amount_keeps_exact_source_span(value, currency, amount):
    (row,) = extract(f"B received optical orders of {value} in Q2 2026.", product="optical")
    assert row.attributes == dict(currency=currency, amount=amount, original=value)


def test_actual_withdrawal_of_a_conditional_order_beats_a_plan():
    for verb in ("will have withdrawn", "would have withdrawn"):
        assert not extract(f"B {verb} optical orders in Q2 2026.", product="optical")
    text = "B withdrew conditional optical orders of $12m in Q2 2026."
    (row,) = extract(text, product="optical")
    assert row.action == "withdrawal" and row.excerpt == text


def test_only_compute_shares_of_a_confirmed_total():
    def orders(value):
        return extract(f"B received optical orders of {value} in Q2 2026.", product="optical")[0]

    total = orders("$12m")
    for value in ("$0", "$15m", "€6m", "up to $6m"):
        assert comparable_share(orders(value), total, same_scope=True) is None
    assert comparable_share(orders("$6m"), total, same_scope=True) == 0.5


@pytest.mark.parametrize("action", ["withdrawn", "cancelled", "postponed", "amended"])
def test_conditional_order_can_be_reversed_in_passive_voice(action):
    text = f"B's conditional optical orders of $12m were {action} in Q2 2026."
    (row,) = extract(text, product="optical")
    assert row.action in {"withdrawal", "cancellation", "delay", "correction"}
    assert not extract(text.replace("were", "will be"), product="optical")


@pytest.mark.parametrize("first", ["C$12m", "₹12m", "£12m", "EUR 12m"])
def test_unsupported_currency_cannot_disappear_from_a_multiple_amount_check(first):
    text = f"B received optical orders of {first}, plus unrelated services of $8m in Q2 2026."
    (row,) = extract(text, product="optical")
    assert row.attributes == {}


def test_irregular_whitespace_in_qualifications():
    denied = "B received optical orders subject\u00a0to financing in Q2 2026."
    assert not extract(denied, product="optical")
    bounded = "B received optical orders of up  to $12m in Q2 2026."
    (row,) = extract(bounded, product="optical")
    assert row.attributes == {} and row.excerpt == bounded


def test_completed_correction_can_add_a_condition():
    text = "B corrected the Q2 2026 optical order disclosure to classify the orders as conditional."
    (row,) = extract(text, product="optical")
    assert row.action == "correction"
