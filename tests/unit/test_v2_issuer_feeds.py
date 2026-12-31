from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest

from news_agent.graph.nodes import _source_is_due
from news_agent.storage.models import Source
from news_agent.v2.eligibility import (
    alert_article_eligibility,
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


@pytest.mark.parametrize("reverse", [False, True])
def test_repeated_release_uses_latest_revision_in_both_orders(monkeypatch, reverse):
    from news_agent.v2 import issuer_feeds

    old = NOW - timedelta(seconds=5)
    rows = [
        entry() | {"published": old.isoformat(), "published_parsed": old.utctimetuple()},
        entry() | {"summary": "Corrected quarterly revenue increased by 12%."},
    ]
    if reverse:
        rows.reverse()
    monkeypatch.setattr(issuer_feeds, "_fetch", lambda *a: b"rss")
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
    result = fetch_releases("AMD", limit=3, now=NOW)
    assert len(result["items"]) == 1
    assert result["items"][0]["text"] == "Corrected quarterly revenue increased by 12%."
    assert result["skipped"] == {"duplicate": 1}


@pytest.mark.parametrize("reverse", [False, True])
def test_release_conflict_is_held_while_other_release_survives(monkeypatch, reverse):
    from news_agent.v2 import issuer_feeds

    rows = [
        entry(),
        entry() | {"title": "Withdrawn: AMD reports quarterly results"},
        entry() | {"link": URL + "-other"},
    ]
    if reverse:
        rows.reverse()
    monkeypatch.setattr(issuer_feeds, "_fetch", lambda *a: b"rss")
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
    result = fetch_releases("AMD", limit=3, now=NOW)
    assert [row["url"] for row in result["items"]] == [URL + "-other"]
    assert result["skipped"]["conflicting_entries"] == 1


def test_dated_update_resolves_same_publication_time_without_changing_event_time(monkeypatch):
    from news_agent.v2 import issuer_feeds

    original = NOW - timedelta(hours=1)
    rows = [
        entry() | {"published": original.isoformat(), "published_parsed": original.utctimetuple()},
        entry() | {
            "published": original.isoformat(), "published_parsed": original.utctimetuple(),
            "title": "Withdrawn: AMD reports quarterly results",
            "updated": NOW.isoformat(), "updated_parsed": NOW.utctimetuple(),
        },
    ]
    monkeypatch.setattr(issuer_feeds, "_fetch", lambda *a: b"rss")
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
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


@pytest.mark.parametrize(
    "change",
    [
        {"link": URL + "?forward=https://foreign.example"},
        {"link": URL.replace("ir.amd.com", "ir.amd.com.foreign.example")},
        {"link": URL.replace("/111/", "/../")},
        {"published": "2026-12-24"},
        {"published": "2026-12-24 00:00:00"},
        {"published_parsed": None, "updated_parsed": NOW.utctimetuple()},
        {"published_parsed": (NOW + timedelta(days=1)).utctimetuple()},
    ],
)
def test_release_rejects_unknown_dates_and_untrusted_links(change):
    assert release_entry("AMD", entry() | change, NOW) is None


def test_fixed_feed_set_and_bounded_text():
    assert 20 <= len(ISSUER_FEEDS) <= 30 and "AAPL" not in ISSUER_FEEDS
    assert issuer_release_url("TSLA", "https://ir.tesla.com/press-release/results-quarter")
    assert not issuer_release_url("TSLA", "https://ir.tesla.com/events")
    result = release_entry(
        "AMD", entry() | {"summary": "<script>untrusted</script>" + "x" * 9000}, NOW
    )
    assert len(result["text"]) == 8000 and "untrusted" not in result["text"]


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


def test_collector_bounds_page_requests_and_ignores_footer_text(monkeypatch):
    from news_agent.v2 import issuer_feeds

    rows = [entry() | {"summary": "", "link": URL + str(i)} for i in range(5)]
    monkeypatch.setattr(
        issuer_feeds.feedparser,
        "parse",
        lambda _: SimpleNamespace(
            bozo=False,
            version="rss20",
            entries=rows,
        ),
    )
    requests = []

    def fetch(client, url, limit):
        requests.append(url)
        return b"<footer>Unrelated text must never become issuer evidence.</footer>"

    monkeypatch.setattr(issuer_feeds, "_fetch", fetch)
    result = fetch_releases("AMD", limit=2, now=NOW)
    assert result["items"] == [] and result["sampled_pages"] == 2
    assert result["skipped"] == {"missing_text": 2, "page_limit": 3}
    assert len(requests) == 3  # One RSS request plus two bounded original-page samples.


def test_issuer_poll_distinguishes_missed_releases_from_duplicates(monkeypatch):
    from news_agent.v2 import issuer_feeds

    rows = [entry(), entry(), entry() | {"link": URL + "2", "summary": ""}]
    monkeypatch.setattr(
        issuer_feeds.feedparser,
        "parse",
        lambda _: SimpleNamespace(bozo=False, version="rss20", entries=rows),
    )

    def fetch(client, url, limit):
        if url == ISSUER_FEEDS["AMD"][0]:
            return b"feed"
        raise OSError("simulated page request failure")

    monkeypatch.setattr(issuer_feeds, "_fetch", fetch)
    result = fetch_releases("AMD", limit=3, now=NOW)
    assert result["entries_examined"] == 3
    assert len(result["items"]) == 1
    assert result["page_errors"] == 1
    assert result["skipped"] == {"duplicate": 1, "page_error": 1}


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


@pytest.mark.parametrize("ticker", "AMD INTC INTU KLAC MCHP MRVL NVDA TER TSLA".split())
def test_alert_issuer_coverage_uses_verified_owner_without_evaluation_roster(ticker):
    from news_agent.alerts.service import MarketAlertService
    from news_agent.settings import Settings
    from news_agent.storage.models import Article

    feed, path, issuer = ISSUER_FEEDS[ticker]
    release_path = "news/earnings" if ticker == "NVDA" else (
        "press-release/earnings" if ticker == "TSLA" else path.lstrip("/") + "111/earnings"
    )
    feed_source = source()
    feed_source.name = ticker
    feed_source.trust_score = 1.0
    feed_source.url = feed_source.external_account = feed
    feed_source.config = feed_source.config | {"issuer_ticker": ticker, "issuer_id": issuer}
    article = Article(
        id=1, source_id=feed_source.id, source_verified=True,
        url="/".join(feed.split("/")[:3]) + "/" + release_path,
        title=f"{ticker} reports earnings alongside $NVDA and $TSLA",
        extracted_text="Revenue decreased by forty percent compared with last year.",
        published_at=NOW, created_at=NOW, updated_at=NOW, revision=1,
        content_hash="fixture", related_tickers=[ticker], category="company_ir",
        provider_metadata={"issuer_id": issuer, "issuer_ticker": ticker},
    )
    assert alert_article_eligibility(feed_source, article, NOW).eligible
    service = MarketAlertService(None, Settings(_env_file=None, openai_api_key=""))
    evidence = service._evidence(article, feed_source)
    assert evidence.tickers == [ticker] and evidence.primary_source
    article.provider_metadata = article.provider_metadata | {"issuer_id": "forged"}
    assert not alert_article_eligibility(feed_source, article, NOW).eligible
    article.provider_metadata = {"issuer_id": issuer, "issuer_ticker": ticker}
    article.source_verified = False
    assert not alert_article_eligibility(feed_source, article, NOW).eligible
    article.source_verified = True
    feed_source.enabled = False
    assert not alert_article_eligibility(feed_source, article, NOW).eligible


def test_inline_releases_are_not_truncated_by_page_budget(monkeypatch):
    rows = [entry() | {"link": URL + str(i)} for i in range(201)]
    monkeypatch.setattr("news_agent.v2.issuer_feeds._fetch", lambda *args: b"feed")
    monkeypatch.setattr("news_agent.v2.issuer_feeds.feedparser.parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
    batch = fetch_releases("AMD", limit=3, now=NOW)
    assert len(batch["items"]) == batch["entries_examined"] == 200
    assert batch["sampled_pages"] == 0
    assert batch["unexamined_entries"] == 1


def test_page_catchup_prioritizes_unseen_and_rotates_correction_checks(monkeypatch):
    rows = [entry() | {"link": URL + str(i), "summary": ""} for i in range(5)]
    urls = [row["link"] for row in rows]
    requests = []

    def fetch(client, url, size):
        requests.append(url)
        return (b'<article class="full-news-article"><p>'
                b'Correction: quarterly revenue decreased by ten percent.</p></article>')

    monkeypatch.setattr("news_agent.v2.issuer_feeds._fetch", fetch)
    monkeypatch.setattr("news_agent.v2.issuer_feeds.feedparser.parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
    first = fetch_releases("AMD", limit=2, now=NOW, known_urls=set(urls[:3]))
    assert [item["url"] for item in first["items"]] == [urls[3], urls[0]]
    assert first["last_page_url"] == urls[0]
    second = fetch_releases("AMD", limit=2, now=NOW, known_urls=set(urls),
                            page_after=first["last_page_url"])
    third = fetch_releases("AMD", limit=2, now=NOW, known_urls=set(urls),
                           page_after=second["last_page_url"])
    assert [item["url"] for item in second["items"]] == urls[1:3]
    assert [item["url"] for item in third["items"]] == urls[3:]
    assert all(item["text"].startswith("Correction:") for item in third["items"])
    assert all(batch["skipped"] == {"page_limit": 3} for batch in (first, second, third))
    assert len(requests) == 9  # Three feeds and six pages; no extra HTTP budget.


@pytest.mark.parametrize("limit", [1, 2])
def test_failed_unseen_pages_do_not_starve_other_pages(monkeypatch, limit):
    rows = [entry() | {"link": URL + str(i), "summary": ""} for i in range(4)]
    urls = [row["link"] for row in rows]
    requested = []

    def fetch(client, url, size):
        if url == ISSUER_FEEDS["AMD"][0]:
            return b"feed"
        requested.append(url)
        raise OSError("Temporary page failure")

    monkeypatch.setattr("news_agent.v2.issuer_feeds._fetch", fetch)
    monkeypatch.setattr("news_agent.v2.issuer_feeds.feedparser.parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
    page_after = unseen_after = None
    for _ in range(4):
        batch = fetch_releases("AMD", limit=limit, now=NOW, known_urls=set(urls[:2]),
                               page_after=page_after, unseen_after=unseen_after)
        page_after = batch["last_page_url"] or page_after
        unseen_after = batch["last_unseen_url"] or unseen_after
    assert set(requested) == set(urls)
    assert len(requested) == 4 * limit


def test_tesla_non_releases_do_not_hide_unknown_links(monkeypatch):
    from news_agent.v2 import issuer_feeds

    origin = "https://ir.tesla.com"
    rows = [
        entry() | {"link": origin + "/webcast-2026-10-21", "title": "Q3 Webcast"},
        entry() | {"link": origin + "/press-release/results"},
        entry() | {"link": origin + "/node/123", "title": "Unknown news"},
    ]
    monkeypatch.setattr(issuer_feeds, "_fetch", lambda *a: b"rss")
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
    batch = fetch_releases("TSLA", limit=3, now=NOW)
    assert [item["url"] for item in batch["items"]] == [rows[1]["link"]]
    assert batch["skipped"] == {"non_release": 1, "invalid_entry": 1}


def test_new_announcement_precedes_rotating_archive_queue(monkeypatch):
    from news_agent.v2 import issuer_feeds

    old = NOW - timedelta(days=6)
    rows = [entry() | {"link": URL + str(i), "summary": "", "published": old.isoformat(),
                      "published_parsed": old.utctimetuple()} for i in range(6)]
    rows.insert(0, entry() | {"summary": ""})
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
    page = b'<article class="full-news-article"><p>Quarterly earnings announcement.</p></article>'
    monkeypatch.setattr(issuer_feeds, "_fetch", lambda *a: page)
    result = fetch_releases(
        "AMD", limit=3, now=NOW, unseen_after=URL + "1", known_urls={URL + "0"}
    )
    assert result["items"][0]["url"] == URL
    assert result["sampled_pages"] == 3


def test_deferred_page_needs_recheck_after_edit_or_failed_fetch(monkeypatch):
    from news_agent.v2 import issuer_feeds

    rows = [entry() | {"link": URL + str(i), "summary": ""} for i in range(2)]
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=rows,
    ))
    page = b'<article class="full-news-article"><p>Quarterly earnings announcement.</p></article>'
    monkeypatch.setattr(issuer_feeds, "_fetch", lambda *a: page)
    known = {row["link"] for row in rows}
    original = fetch_releases("AMD", limit=2, now=NOW, known_urls=known)
    checks = original["page_checks"]
    rows[1]["title"] += " revised"
    edited = fetch_releases("AMD", limit=1, now=NOW, known_urls=known, page_checks=checks)
    assert edited["pending_pages"] == 1 and len(edited["page_checks"]) == 1

    def fail_page(client, url, size):
        if url in known:
            raise OSError("offline")
        return b"rss"

    monkeypatch.setattr(issuer_feeds, "_fetch", fail_page)
    failed = fetch_releases("AMD", limit=1, now=NOW, known_urls=known, page_checks=checks)
    assert failed["page_errors"] == 1 and not failed["page_checks"]


def test_cisco_normalizes_only_its_own_tracking_label_and_strips_feed_footer():
    link = "https://newsroom.cisco.com/c/r/newsroom/en/us/a/y2026/m11/earnings.html"
    row = entry() | {
        "link": link + "?source=rss",
        "summary": "Quarterly results announced.<br /><b>More RSS Feeds: </b>Other links",
    }
    result = release_entry("CSCO", row, NOW)
    assert result["url"] == link and result["text"] == "Quarterly results announced."
    assert not issuer_release_url("CSCO", row["link"])
    for bad in (link + "?bad&source=rss", link.replace("com/", "com.evil/"),
                link.replace("m11", "m13"), link.replace("earnings", "../report")):
        assert release_entry("CSCO", row | {"link": bad}, NOW) is None


def test_microsoft_uses_original_html_or_reports_missing_text():
    link = "https://news.microsoft.com/source/2026/12/02/quarterly-results/"
    row = entry() | {"link": link, "summary": "The post results appeared first on Source."}
    for content in (None, [], [{}], [{"value": "stub", "type": "text/plain"}]):
        assert release_entry("MSFT", row | {"content": content}, NOW)["text"] == ""
    row["content"] = [{"type": "text/html", "value": "<p>Company results</p><script>spam</script>"}]
    assert release_entry("MSFT", row, NOW)["text"] == "Company results"
    assert not issuer_release_url("MSFT", link.replace("2026/12/02/", "tag/"))


def test_cisco_title_only_entry_reads_announcement_without_navigation(monkeypatch):
    from news_agent.v2 import issuer_feeds

    link = "https://newsroom.cisco.com/c/r/newsroom/en/us/a/y2026/m11/meeting.html"
    row = entry() | {"title": "Meeting", "link": link + "?source=rss",
                     "summary": "Meeting<br /><b>More RSS Feeds: </b>Extra links"}
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: SimpleNamespace(
        entries=[row], bozo=False, version="rss20"
    ))
    page = (
        b"<p>Site navigation</p><article class='container newsroom-article-body'>"
        b"<p>Management will meet with shareholders next week.</p></article>"
    )
    monkeypatch.setattr(issuer_feeds, "_fetch", lambda _, url, limit: page if url == link else b"")
    result = fetch_releases("CSCO", limit=1, now=NOW)
    assert result["sampled_pages"] == 1
    assert result["items"][0]["text"] == "Management will meet with shareholders next week."
