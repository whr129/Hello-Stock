"""A calendar month must not turn a disclosed correction into a forecast."""

import pytest

from news_agent.discovery.extraction import comparable_share, extract


def test_only_completed_orders_and_reversals_keep_their_original_spans():
    order = "12 May 2026: B received optical orders of US$12m in Q2 2026."
    reversal = "In May 2026, B withdrew conditional optical orders in Q2 2026."
    body = (
        "On May 9, B may receive optical orders in Q2 2026. "
        "B received nonoptical orders in Q2 2026. "
        "B didn’t receive optical orders in Q2 2026. "
        "B received conditional optical orders in Q2 2026. "
        f"{order}\r\n{reversal} "
        "B received optical orders pending approval in Q2 2026."
    )
    received, withdrawn = extract(body, product="optical")
    assert (received.action, received.offset, received.excerpt) == (
        "order", body.index(order), order
    )
    assert received.attributes == {"currency": "USD", "amount": "12000000", "original": "US$12m"}
    assert (withdrawn.action, withdrawn.offset, withdrawn.excerpt) == (
        "withdrawal", body.index(reversal), reversal
    )


@pytest.mark.parametrize(
    "text",
    [
        "B received optical orders in Q2 2026\nSeparately, D reported a $850m acquisition.",
        "It is not true that\nB received optical orders in Q2 2026.",
        "B received optical orders in Q2 2026\nonly if the trial passed.",
    ],
)
def test_ambiguous_multiline_statement_is_held(text):
    assert not extract(text, product="optical")


@pytest.mark.parametrize(
    "quantity",
    ["C$12m", "−$12m", "CAD $12m", "$2 trillion", "$20–30 million", "$1,200", "$12m-$18m",
     "about $12m"],
)
def test_unsupported_amount_keeps_disclosure_without_a_false_normalization(quantity):
    text = f"B withdrew optical orders of {quantity} in Q2 2026."
    (row,) = extract(text, product="optical")
    assert row.excerpt == text and row.action == "withdrawal"
    assert row.attributes == {}


def test_currency_and_scale_stay_bound_to_their_own_sentence():
    body = (
        "B received optical orders of €1.5bn in Q2 2026. "
        "B received optical orders of EUR 12k in Q3 2026."
    )
    assert [r.attributes for r in extract(body, product="optical")] == [
        {"currency": "EUR", "amount": "1500000000.0", "original": "€1.5bn"},
        {"currency": "EUR", "amount": "12000", "original": "EUR 12k"},
    ]


def test_only_compute_shares_of_a_confirmed_total():
    def orders(value):
        return extract(f"B received optical orders of {value} in Q2 2026.", product="optical")[0]

    total = orders("$12m")
    for value in ("$0", "$15m", "€6m", "up to $6m"):
        assert comparable_share(orders(value), total, same_scope=True) is None
    assert comparable_share(orders("$6m"), total, same_scope=True) == 0.5


@pytest.mark.parametrize("action,expected", [
    ("withdrawn", "withdrawal"), ("cancelled", "cancellation"),
    ("postponed", "delay"), ("amended", "correction"),
])
def test_conditional_order_can_be_reversed_in_passive_voice(action, expected):
    text = f"B's conditional optical orders of $12m were {action} in Q2 2026."
    (row,) = extract(text, product="optical")
    assert row.action == expected
    assert not extract(text.replace("were", "will be"), product="optical")


def test_unsupported_currency_cannot_disappear_from_a_multiple_amount_check():
    text = "B received optical orders of ₹12m, plus unrelated services of $8m in Q2 2026."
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
