from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest

from news_agent.graph.nodes import _source_is_due
from news_agent.storage.models import Source
from news_agent.v2 import issuer_feeds
from news_agent.v2.eligibility import (
    approved_source,
    review_eligibility,
)
from news_agent.v2.feed_catalog import ISSUER_FEEDS, _fetch, _ReleasePage, issuer_release_url
from news_agent.v2.health import feed_health
from news_agent.v2.issuer_feeds import fetch_releases, release_entry
from news_agent.v2.models import MarketObservation
from news_agent.v2.projection import covered_issuers

NOW = datetime(2026, 12, 24, 7, tzinfo=UTC)
URL = "https://ir.amd.com/news-events/press-releases/detail/111/quarter-results"
ISSUER = ISSUER_FEEDS["AMD"][2]


def source():
    return Source(
        id=7,
        url=ISSUER_FEEDS["AMD"][0],
        external_account=ISSUER_FEEDS["AMD"][0],
        provider="issuer_rss",
        owner_user_id=None,
        enabled=True,
        config={
            "research_enabled": True,
            "research_review_kind": "issuer_release",
            "issuer_ticker": "AMD",
            "issuer_id": ISSUER,
            "pipeline_tier": "v2_issuer",
            "alert_enabled": False,
        },
    )


def entry():
    return {
        "title": "AMD reports quarterly results",
        "link": URL,
        "published": NOW.isoformat(),
        "published_parsed": NOW.utctimetuple(),
        "summary": "<p>Company revenue increased by 10% in the latest quarter.</p>",
    }


def stub_feed(monkeypatch, rows, fetch=lambda *_: b"rss"):
    feed = SimpleNamespace(bozo=False, version="rss20", entries=rows)
    monkeypatch.setattr(issuer_feeds, "_fetch", fetch)
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: feed)


def test_dated_update_resolves_same_publication_time_without_changing_event_time(monkeypatch):
    original = NOW - timedelta(hours=1)
    rows = [
        entry() | {"published": original.isoformat(), "published_parsed": original.utctimetuple()},
        entry() | {
            "published": original.isoformat(), "published_parsed": original.utctimetuple(),
            "title": "Withdrawn: AMD reports quarterly results",
            "updated": NOW.isoformat(), "updated_parsed": NOW.utctimetuple(),
        },
    ]
    stub_feed(monkeypatch, rows)
    for batch in (rows, list(reversed(rows))):
        rows[:] = batch
        chosen, = fetch_releases("AMD", limit=3, now=NOW)["items"]
        assert chosen["title"].startswith("Withdrawn:")
        assert chosen["published_at"] == original
        assert chosen["updated_at"] == NOW


def test_one_clean_poll_covers_only_its_owner_after_activation():
    feed = source()
    feed.last_success_at = NOW
    owner = SimpleNamespace(issuer_id=ISSUER, ticker="AMD", aliases=[])
    other = SimpleNamespace(issuer_id="different", ticker="OTHER", aliases=[])
    assert not _source_is_due(feed, None)
    assert feed_health([feed], NOW)["issuer_release"] == {"approved": 1, "fresh": 1, "errors": 0}
    assert covered_issuers([feed], [owner, other], NOW, NOW) == {ISSUER}
    owner.ticker = "OTHER"
    assert not covered_issuers([feed], [owner], NOW, NOW)
    owner.aliases = ["AMD"]
    assert not covered_issuers([feed], [owner], NOW + timedelta(hours=3), NOW)
    assert not covered_issuers([feed], [owner], NOW, NOW + timedelta(seconds=1))
    feed.last_error = "Partial original-page failures"
    assert not covered_issuers([feed], [owner], NOW, NOW)


def test_fetch_rejects_redirect_and_oversize_response():
    response = BytesIO(b"12345")
    response.url = URL + "/redirected"
    with pytest.raises(ValueError, match="redirect"):
        _fetch(SimpleNamespace(open=lambda *a, **k: response), URL, 4)
    response = BytesIO(b"12345")
    response.url = URL
    with pytest.raises(ValueError, match="size"):
        _fetch(SimpleNamespace(open=lambda *a, **k: response), URL, 4)


def test_release_evidence_skips_repeated_title_and_keeps_the_opening_list():
    page = _ReleasePage("Issuer reports results")
    page.feed(
        '<article class="full-news-article"><p><b>Issuer reports results</b></p>'
        "<p>Issuer (NASDAQ: TEST):</p><ul><li>Revenue rose 7%.</li>"
        "<li><b>Profit doubled.</b><script>ignored</script></li></ul>"
        "<ul><li>Unrelated navigation</li></ul></article><footer>Outside</footer>"
    )
    page.close()
    assert page.paragraph == "Issuer (NASDAQ: TEST): Revenue rose 7%. Profit doubled."
    page = _ReleasePage("Quarterly results")
    page.feed(
        '<article class="full-news-article"><ul><li>Download PDF</li></ul>'
        '<ul class="bwlistdisc"><li>Sales rose 5%.</li><li>Outlook raised.</li></ul>'
        "<p>Issuer (NASDAQ: TEST):</p></article>"
    )
    assert page.paragraph == "Sales rose 5%. Outlook raised."
    page = _ReleasePage("Quarterly results")
    page.feed(
        '<article class="full-news-article"><p>NEWS SUMMARY</p>'
        '<ul class="bwlistsquare"><li>Quarterly revenue increased 9%.</li></ul></article>'
    )
    assert page.paragraph == "NEWS SUMMARY Quarterly revenue increased 9%."


def test_issuer_review_requires_exact_direct_owner_and_active_membership():
    observation = MarketObservation(
        source_id=7,
        public=True,
        url=URL,
        title=entry()["title"],
        excerpt="Company revenue increased by 10% in the latest quarter.",
        published_at=NOW,
        observed_at=NOW,
        metadata_json={"issuer_id": ISSUER, "issuer_ticker": "AMD"},
    )
    kwargs = dict(member_issuer_ids={ISSUER}, direct_issuer_ids={ISSUER}, now=NOW)
    assert review_eligibility(source(), observation, **kwargs).eligible
    for change in (
        {"member_issuer_ids": set()},
        {"direct_issuer_ids": {ISSUER, "other"}},
        {"direct_issuer_ids": {"other"}},
    ):
        assert not review_eligibility(source(), observation, **(kwargs | change)).eligible
    observation.published_at = NOW - timedelta(days=4)
    assert review_eligibility(source(), observation, **kwargs).reason == "stale_issuer_release"
    observation.published_at = NOW
    observation.title = "AMD to report quarterly results via webcast"
    result = review_eligibility(source(), observation, **kwargs)
    assert result.reason == "promotional_or_calendar_release"
    for title in ("Draft: AMD quarterly earnings", "Withdrawn: AMD quarterly earnings"):
        observation.title = title
        assert not review_eligibility(source(), observation, **kwargs).eligible
    for title in ("AMD guidance withdrawn", "AMD updates draft regulations"):
        observation.title = title
        assert review_eligibility(source(), observation, **kwargs).eligible
    forged = source()
    forged.config = forged.config | {"issuer_id": "another"}
    assert approved_source(forged) is None

    forged = source()
    forged.owner_user_id = 42
    assert approved_source(forged) is None


def test_failed_unseen_pages_do_not_starve_other_pages(monkeypatch):
    limit = 1
    rows = [entry() | {"link": URL + str(i), "summary": ""} for i in range(4)]
    urls = [row["link"] for row in rows]
    requested = []

    def fetch(client, url, size):
        if url == ISSUER_FEEDS["AMD"][0]:
            return b"feed"
        requested.append(url)
        raise OSError("Temporary page failure")

    stub_feed(monkeypatch, rows, fetch)
    page_after = unseen_after = None
    for _ in range(4):
        batch = fetch_releases("AMD", limit=limit, now=NOW, known_urls=set(urls[:2]),
                               page_after=page_after, unseen_after=unseen_after)
        page_after = batch["last_page_url"] or page_after
        unseen_after = batch["last_unseen_url"] or unseen_after
    assert set(requested) == set(urls)
    assert len(requested) == 4 * limit


def test_tesla_non_releases_do_not_hide_unknown_links(monkeypatch):
    origin = "https://ir.tesla.com"
    rows = [
        entry() | {"link": origin + "/webcast-2026-10-21", "title": "Q3 Webcast"},
        entry() | {"link": origin + "/press-release/results"},
        entry() | {"link": origin + "/node/123", "title": "Unknown news"},
    ]
    stub_feed(monkeypatch, rows)
    batch = fetch_releases("TSLA", limit=3, now=NOW)
    assert [item["url"] for item in batch["items"]] == [rows[1]["link"]]
    assert batch["skipped"] == {"non_release": 1, "invalid_entry": 1}


def test_microsoft_uses_original_html_or_reports_missing_text():
    link = "https://news.microsoft.com/source/2026/12/02/quarterly-results/"
    row = entry() | {"link": link, "summary": "The post results appeared first on Source."}
    for content in (None, [], [{}], [{"value": "stub", "type": "text/plain"}]):
        assert release_entry("MSFT", row | {"content": content}, NOW)["text"] == ""
    row["content"] = [{"type": "text/html", "value": "<p>Company results</p><script>spam</script>"}]
    assert release_entry("MSFT", row, NOW)["text"] == "Company results"
    assert not issuer_release_url("MSFT", link.replace("2026/12/02/", "tag/"))
