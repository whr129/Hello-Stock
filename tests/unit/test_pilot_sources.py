from datetime import UTC, datetime

from news_agent.v2.pilot_sources import check_halts, check_releases

NOW = datetime(2026, 12, 24, 7, tzinfo=UTC)


def test_halts_use_exchange_time_instead_of_midnight_rss_stamp():
    row = {
        "ndaq_haltdate": "12/23/2026",
        "ndaq_halttime": "20:56:00.066",
        "ndaq_market": "NASDAQ",
        "ndaq_issuesymbol": "ABC",
        "ndaq_reasoncode": "T12",
        "published": "Wed, 23 Dec 2026 05:00:00 GMT",
    }
    result = check_halts(
        [
            row,
            row,
            dict(row, ndaq_market="AMEX"),
            dict(row, ndaq_halttime="bad"),
            dict(row, ndaq_issuesymbol="XYZ"),
            dict(row, ndaq_haltdate="12/26/2026"),
        ],
        NOW,
        {"ABC"},
    )
    assert result["nasdaq_events"] == 2 and result["matched_symbols"] == 1
    assert result["latest_utc"] == "2026-12-24T01:56:00.066000+00:00"


def test_release_quality_rejects_foreign_links_updated_only_and_empty_bodies():
    row = {
        "link": "https://ir.amd.com/news-events/press-releases/detail/111/report",
        "title": "Quarter results",
        "summary": "The company reported its financial results today.",
        "published_parsed": NOW.utctimetuple(),
    }
    result = check_releases(
        "AMD",
        [
            row,
            row,
            dict(row, link="https://ir.amd.com.attacker.example/report"),
            dict(row, link=row["link"] + "2", summary="<p> </p>"),
            dict(
                row,
                link=row["link"] + "3",
                published_parsed=None,
                updated_parsed=NOW.utctimetuple(),
            ),
        ],
        NOW,
    )
    assert result["original_links"] == 3
    assert result["dated"] == 2 and result["with_evidence"] == 1
    assert result["latest_utc"] == NOW.isoformat()


def test_probe_rejects_bad_feeds_and_omits_unchecked_membership(monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace

    from news_agent.v2 import pilot_sources

    def fetch(request, timeout):
        xml = b'<rss version="2.0"><channel><item><title>Report</title></item></channel></rss>'
        response = BytesIO(xml)
        response.url = request.full_url
        return response

    monkeypatch.setattr(pilot_sources, "build_opener", lambda *_: SimpleNamespace(open=fetch))
    sources = pilot_sources.probe([])["sources"]
    assert "error" in sources["halts"]
    assert sources["NVDA"]["original_links"] == 0
    assert "candidate_match" not in sources["NVDA"]
    members = [{"ticker": "NVDA", "issuer_id": "sec-cik-0001045810"}]
    sources = pilot_sources.probe(members)["sources"]
    assert sources["NVDA"]["candidate_match"] and not sources["AMD"]["candidate_match"]


def test_discovery_counts_unique_mentions_without_attributing_ambiguous_names():
    import pytest

    from news_agent.v2.pilot_sources import check_headlines

    members = [
        {"ticker": "AAA", "aliases": ["AAAB"], "issuer_id": "1", "news_names": ["One"]},
        {"ticker": "BBB", "name": "B & B", "issuer_id": "2", "news_names": ["One"]},
        {"ticker": "CCC", "issuer_id": "3"},
    ]
    item = {"title": "One AAA $AAAB. B & B", "link": "https://news.example/1"}
    result = check_headlines(
        [
            item,
            dict(item, link=item["link"] + "#top"),
            dict(item, title="NASDAQ: AAA", link="https://news.example/2"),
            dict(item, title="One $AAABX CCC", link="https://news.example/3"),
            dict(item, title="$CCC", link="https://user:secret@news.example/1"),
        ],
        members,
    )
    assert result == {
        "discovery_only": True,
        "issuers_checked": 3,
        "issuers_mentioned": 2,
        "links_per_ticker": {"AAA": 2, "BBB": 1},
    }
    with pytest.raises(ValueError, match="Ambiguous"):
        check_headlines([], [*members, {"ticker": "AAAB", "issuer_id": "4"}])


def test_page_sample_fetches_only_one_dated_same_host_press_release(monkeypatch):
    from news_agent.v2 import pilot_sources

    prefix = "https://www.intc.com/news-events/press-releases/detail/"
    row = {"title": "Report", "published_parsed": NOW.utctimetuple(), "link": prefix + "1/first"}
    requests = []
    body = (
        b"<p>Unrelated footer or generic page text is not a release.</p>"
        b'<article class="full-news-article"><p>  </p>'
        b"<p><script>const unrelated = 'long enough to look like a release';</script></p>"
    )

    def fetch(client, url, limit):
        requests.append(url)
        return body

    monkeypatch.setattr(pilot_sources, "_fetch", fetch)
    rows = [
        dict(row, link="https://foreign.example/1/first"),
        dict(row, link=prefix + "1/../escape"),
        dict(row, link=prefix + "2/undated", published_parsed=None),
        row,
        dict(row, link=prefix + "3/last"),
    ]
    assert pilot_sources.check_page(None, "INTC", rows, NOW) == "no_description"
    assert requests == [row["link"]]
    body += b"<p>Our results for Q3 grew by 15%.</p></article>"
    assert pilot_sources.check_page(None, "INTC", rows, NOW) == "article_paragraph_found"
