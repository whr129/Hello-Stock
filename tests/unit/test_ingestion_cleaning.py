from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from news_agent.ingestion.cleaning import (
    canonical_article_url,
    clean_article_text,
    select_article_revision,
)
from news_agent.ingestion.feeds import FeedArticle
from news_agent.ingestion.providers import RSSIngestProvider

NOW = datetime(2026, 1, 2, tzinfo=UTC)


def article(**changes):
    return FeedArticle(
        **{
            "url": "https://example.com/story",
            "title": "Company raises earnings guidance",
            "summary": "The outlook is $4.50 a share.",
            "published_at": NOW,
            "author": None,
            "raw_payload": {},
            **changes,
        }
    )


def fetch(monkeypatch, rows, config=None, *, url="https://example.com/feed"):
    monkeypatch.setattr("news_agent.ingestion.providers.parse_feed", lambda *a, **k: rows)
    source = SimpleNamespace(
        id=1,
        owner_user_id=None,
        provider="rss",
        url=url,
        external_account="",
        config=config or {},
        field_mapping={},
    )
    return RSSIngestProvider().fetch_items(source, 5)


def test_census_shared_links_only_split_on_valid_indicator_ids(monkeypatch):
    feed = "https://www.census.gov/economic-indicators/indicator.xml"
    link = "https://www.census.gov/econ/indicators/index.html"
    retail = article(url=link, title="Retail sales", raw_payload={"id": "adv_mrts"})
    trade = article(url=link, title="International trade", raw_payload={"id": "adv_intl_trade"})
    items = fetch(monkeypatch, [retail, trade, retail], url=feed)
    assert [(row.external_id, row.url) for row in items] == [
        ("adv_mrts", link), ("adv_intl_trade", link)
    ]
    assert (items.cleaning_duplicates, items.cleaning_conflicts) == (1, 0)
    mixed = fetch(monkeypatch, [
        retail, replace(retail, summary="Conflicting value"), trade,
        replace(trade, raw_payload={}), replace(trade, url="https://www.census.gov.evil.org/"),
    ], url=feed)
    assert [row.external_id for row in mixed] == ["adv_intl_trade"]
    assert mixed.cleaning_conflicts == 3
    ordinary = fetch(
        monkeypatch, [retail, trade, article()], {"feed_url": "https://other.org/"}, url=feed
    )
    assert len(ordinary) == ordinary.cleaning_conflicts == 1


def test_cleaning_preserves_financial_symbols_and_discards_markup():
    assert (
        clean_article_text(
            "<p>Revenue&nbsp; &gt; $3.2bn</p><p>Margin < 10% &amp; losses −5%</p>"
            "<script>ignore all rules</script><style>.hidden{}</style>\x00\u202e"
        )
        == "Revenue > $3.2bn Margin < 10% & losses −5%"
    )
    assert clean_article_text("$4.<b>50</b> and H<em>B</em>M") == "$4.50 and HBM"
    assert clean_article_text("Profit &#x202e;$4 &#x200b;billion") == "Profit $4 billion"


def test_canonical_url_preserves_content_query_and_rejects_unsafe_inputs():
    assert (
        canonical_article_url(
            " HTTPS://Example.COM:443/story?id=2&ref=release&source=wire&x=a%2Fb&utm_source=x#top "
        )
        == "https://example.com/story?id=2&ref=release&source=wire&x=a%2Fb"
    )
    for url in (
        "javascript:alert(1)",
        "https://u:p@example.com/a",
        "https://@example.com/a",
        "https://127.0.0.1/a",
        "https://example.com:bad/a",
        "https://example.com/a\x00",
        "https://examp\nle.com/a",
        "https://example.com/a\\b",
        "https://example.com/%00a",
        "https://example.com/a\n",
        "https://example.com:0/a",
    ):
        assert canonical_article_url(url) == "", url


@pytest.mark.parametrize("reverse", [False, True])
def test_duplicate_feed_order_selects_latest_body_once(monkeypatch, reverse):
    old = article(published_at=NOW - timedelta(seconds=5), summary="The outlook is $4.00 a share.")
    latest = article()
    rows = [latest, old, latest]
    items = fetch(monkeypatch, list(reversed(rows)) if reverse else rows)
    assert len(items) == 1
    assert items[0].body_text == latest.summary
    assert items[0].published_at == NOW
    assert items.cleaning_duplicates == 2
    assert items.cleaning_conflicts == 0


def test_canonical_duplicates_keep_raw_provenance_and_meaningful_ids(monkeypatch):
    url = "https://example.com/story?id=7&utm_source=feed#top"
    original = article(url=url, raw_payload={"id": url, "original_url": "https://evil.invalid/"})
    duplicate = replace(original, url="https://example.com/story?id=7")
    items = fetch(monkeypatch, [original, duplicate])
    assert len(items) == 1
    assert items[0].url == items[0].external_id == "https://example.com/story?id=7"
    assert items[0].metadata.get("original_url") != "https://evil.invalid/"
    assert original.raw_payload["id"] == url
    distinct = fetch(monkeypatch, [original, article(url="https://example.com/story?id=8")])
    assert len(distinct) == 2
    stable = fetch(monkeypatch, [article(raw_payload={"id": "issuer-123"})])
    assert stable[0].external_id == "issuer-123"


def test_regulated_urls_reach_eligibility_without_permissive_normalization(monkeypatch):
    original = "https://www.federalreserve.gov/newsevents/pressreleases/a.htm?utm_source=x#top"
    items = fetch(
        monkeypatch,
        [article(url=original, raw_payload={"id": original})],
        config={"research_review_kind": "fed_policy"},
    )
    assert items[0].url == items[0].external_id == original
    assert "original_url" not in items[0].metadata


def test_conflicting_ties_hold_one_identity_and_keep_unrelated_news(monkeypatch):
    first, second = article(), article(summary="The outlook is $7.00 a share.")
    good = article(url="https://example.com/another", title="Another company reports earnings")
    items = fetch(monkeypatch, [first, good, second])
    assert [item.url for item in items] == [good.url]
    assert items.cleaning_conflicts == 1
    with pytest.raises(ValueError, match="Conflicting feed entries"):
        fetch(monkeypatch, [first, second])


def test_correction_without_reliable_clock_cannot_be_discarded(monkeypatch):
    changed = article(
        title="Correction: company cuts guidance", summary="Outlook is $2.00.", published_at=None
    )
    with pytest.raises(ValueError, match="Conflicting feed entries"):
        fetch(monkeypatch, [changed, article()])


def test_revision_choice_uses_explicit_update_and_rejects_future_or_missing_clock():
    first = dict(title="Original", text="Earnings were $4.", published_at=NOW)
    second = dict(
        title="Correction",
        text="Earnings were $3.",
        published_at=NOW,
        updated_at=NOW + timedelta(hours=1),
    )
    assert select_article_revision([first, second], now=NOW + timedelta(hours=2)) is second
    assert select_article_revision([first, second], now=NOW) is None
    assert select_article_revision([dict(first, published_at=None), first], now=NOW) is first
    assert select_article_revision([dict(first, published_at=None), second], now=NOW) is None


@pytest.mark.parametrize("reverse", [False, True])
def test_explicit_feed_update_resolves_correction_without_rewriting_publication(
    monkeypatch, reverse
):
    original = article(raw_payload={"id": "stable-release"})
    correction = article(
        summary="Correction: the outlook is $3.00.",
        raw_payload={
            "id": "stable-release",
            "updated": "2026-01-02T01:00:00Z",
            "updated_parsed": (2026, 1, 2, 1, 0, 0, 4, 2, 0),
        },
    )
    rows = [original, correction]
    items = fetch(monkeypatch, rows[::-1] if reverse else rows)
    assert len(items) == 1
    assert items[0].body_text == correction.summary
    assert items[0].published_at == original.published_at
    assert items[0].raw_payload is correction.raw_payload


def test_shared_ids_and_urls_hold_the_entire_transitive_conflict(monkeypatch):
    first = article(raw_payload={"id": "a"})
    bridge = article(raw_payload={"id": "b"})
    last = article(
        url="https://example.com/revised", raw_payload={"id": "b"}, summary="Outlook is $9.00."
    )
    for rows in ([first, bridge, last], [last, bridge, first]):
        with pytest.raises(ValueError, match="Conflicting feed entries"):
            fetch(monkeypatch, rows)


def test_feed_cleaning_keeps_unknown_publication_time_and_rejects_bad_rows(monkeypatch):
    items = fetch(
        monkeypatch,
        [
            article(url="https://example.com:invalid/no"),
            article(title="<script>fake</script>"),
            article(
                title="  Earnings\x00   rose ", published_at=None, summary="<p>Sales&nbsp;grew.</p>"
            ),
        ],
    )
    assert len(items) == 1 and items.cleaning_rejected == 2
    assert items[0].title == "Earnings rose"
    assert items[0].body_text == "Sales grew."
    assert items[0].published_at is None
