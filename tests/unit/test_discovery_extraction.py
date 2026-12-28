"""A calendar month must not turn a disclosed correction into a forecast."""

import pytest

from news_agent.discovery.extraction import extract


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
