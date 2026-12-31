"""A calendar month must not turn a disclosed correction into a forecast."""

from news_agent.discovery.extraction import extract


def test_only_completed_orders_and_reversals_keep_their_original_spans():
    order = "12 May 2026: B received optical orders of US$12m in Q2 2026."
    correction = "B corrected the Q2 2026 optical order disclosure to classify it as conditional."
    reversal = "In May 2026, B withdrew conditional optical orders in Q2 2026."
    body = (
        "On May 9, B may receive optical orders in Q2 2026. "
        "B received nonoptical orders in Q2 2026. "
        "B didn’t receive optical orders in Q2 2026. "
        "B received conditional optical orders in Q2 2026. "
        f"{order}\r\n{correction} {reversal} "
        "B received optical orders pending approval in Q2 2026."
    )
    received, corrected, withdrawn = extract(body, product="optical")
    assert (corrected.action, corrected.excerpt) == ("correction", correction)
    assert (received.action, received.offset, received.excerpt) == (
        "order", body.index(order), order
    )
    assert received.attributes == {"currency": "USD", "amount": "12000000", "original": "US$12m"}
    assert (withdrawn.action, withdrawn.offset, withdrawn.excerpt) == (
        "withdrawal", body.index(reversal), reversal
    )


def test_ambiguous_multiline_statement_is_held():
    assert not extract(
        "It is not true that\nB received optical orders in Q2 2026.", product="optical"
    )
