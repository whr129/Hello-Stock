"""Only reviewed Tesla non-release categories can be excluded from feed coverage."""

from news_agent.v2.feed_catalog import tesla_non_release

ROOT = "https://ir.tesla.com"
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
