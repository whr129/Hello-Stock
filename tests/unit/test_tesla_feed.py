"""Only reviewed Tesla non-release categories can be excluded from feed coverage."""

import pytest

from news_agent.v2.feed_catalog import issuer_release_url, tesla_non_release

ROOT = "https://ir.tesla.com"
SUMMARY = "Earnings date: October 21. Press release reference. Event reference. Shareholder letter."
CALENDAR = """
<div class="node node--type-quarterly-update node--view-mode-rss ds-1col clearfix">
  Q4 2026
  <div class="field-label-inline">Year</div> 2026
  <div class="field-label-inline">Quarter</div> Q4
  <div class="field-label-inline">Earnings date</div>
  <time datetime="2027-01-27T12:00:00Z">Jan 27, 2027</time>
</div>
"""


def test_quarterly_calendar_before_results_requires_consistent_date_and_no_other_content():
    entry = {"link": ROOT + "/node/2620", "title": "Q4 2026", "summary": CALENDAR}
    assert tesla_non_release(entry)
    assert not tesla_non_release({**entry, "title": "Q3 2026"})
    for summary in (
        CALENDAR.replace("quarterly-update", "press-release"),
        CALENDAR.replace("2027-01-27", "2027-02-30"),
        CALENDAR.replace("Jan 27", "Jan 28"),
        CALENDAR.replace("</time>", "</time> Revenue rose 10%"),
        CALENDAR.replace("</time>", '</time><a href="/press-release/results"></a>'),
    ):
        assert not tesla_non_release({**entry, "summary": summary})


@pytest.mark.parametrize("entry", [
    {"link": ROOT + "/webcast-2026-10-21"},
    {"link": ROOT + "/webcast-2026-07-22"},
    {"link": ROOT + "/voluntary-retail-voting-program"},
    {"link": ROOT + "/node/2591",
     "title": "Tesla, Inc. Q3 2026 Financial Results and Q&A Webcast"},
    {"link": ROOT + "/node/2591",
     "title": "Tesla, Inc. Q3 2026 Financial Results and Q&amp;A Webcast"},
    {"link": ROOT + "/node/2580", "title": "Q3 2026", "summary": SUMMARY},
    {"link": ROOT + "/node/2580", "title": "Q3 2026",
     "summary": "<p>Earnings date</p><p>Press release reference</p>"
                "<p>Event reference</p><p>Shareholder letter</p>"},
])
def test_reviewed_non_release_entries(entry):
    assert tesla_non_release(entry)
    assert not issuer_release_url("TSLA", entry["link"])


@pytest.mark.parametrize("link", [
    None, 2591, "", ROOT + "/unknown", ROOT + "/node/not-numeric",
    ROOT + "/webcast-2026-02-30", ROOT + "/webcast-2026-10-21/extra",
    ROOT + "/redirect/webcast-2026-10-21", ROOT + "/%77ebcast-2026-10-21",
    "http://ir.tesla.com/webcast-2026-10-21",
    "https://ir.tesla.com.evil.invalid/webcast-2026-10-21",
    "https://ir.tesla.com@evil.invalid/webcast-2026-10-21",
    "https://evil.invalid@ir.tesla.com/webcast-2026-10-21",
    "https://ir.tesla.com:443/webcast-2026-10-21",
    "https://ir.teslа.com/webcast-2026-10-21",  # Cyrillic a
    ROOT + "/webcast-2026-10-21?redirect=elsewhere",
    ROOT + "/webcast-2026-10-21?", ROOT + "/webcast-2026-10-21#",
    " " + ROOT + "/webcast-2026-10-21", ROOT + "/webcast-2026-10-21\n",
    ROOT + "/webcast-2026-10-21\x00",
])
def test_unknown_or_noncanonical_urls_are_not_excluded(link):
    assert not tesla_non_release({"link": link, "title": "Q3 2026", "summary": SUMMARY})


@pytest.mark.parametrize("title, summary", [
    ("Q3 2026", None), ("Q3 2026", "Quarterly earnings results"),
    ("Q3 2026", SUMMARY.replace("Event reference", "Event")),
    ("Q3 2026", SUMMARY.replace("Shareholder letter", "Shareholder")),
    ("Q3 2026", SUMMARY.replace("Earnings date", "Earnings")),
    ("Q3 2026", SUMMARY.replace("Press release reference", "Press release")),
    ("Tesla reports quarterly earnings", SUMMARY), ("Q5 2026", SUMMARY),
    (None, SUMMARY), ("Financial Results and Q&A Webcast", SUMMARY),
])
def test_numeric_nodes_need_strong_content_evidence(title, summary):
    assert not tesla_non_release({"link": ROOT + "/node/2580", "title": title, "summary": summary})


def test_release_path_contract_is_unchanged():
    link = ROOT + "/press-release/tesla-releases-q3-2026-financial-results"
    assert issuer_release_url("TSLA", link)
    assert not tesla_non_release({"link": link, "title": "Q3 2026", "summary": SUMMARY})
