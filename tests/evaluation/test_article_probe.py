"""Offline boundaries for the fixed public-article benchmark."""

from datetime import UTC, datetime

import article_probe as probe
import httpx
import pytest
from article_events import candidate, event_request, local_citation

SOURCE = dict(
    id="A01", url="https://www.gov.uk/government/news/example", title="Example", company_hint="Meta"
)
NOW = datetime(2026, 12, 31, tzinfo=UTC)


def payload():
    return dict(
        base_path="/government/news/example",
        title="Example",
        document_type="press_release",
        locale="en",
        first_published_at="2026-12-01T00:00:00+00:00",
        public_updated_at="2026-12-02T00:00:00+00:00",
        links={
            "organisations": [
                {"base_path": "/government/organisations/competition-and-markets-authority"}
            ]
        },
        details={"body": "<p>Meta faces a new investigation into commercial conduct. </p>" * 12},
    )


def test_filters_quotes_and_contacts_keeps_qualifications():
    value = payload()
    value["details"]["body"] += (
        "<p>A Person, chief executive, said:</p>"
        "<blockquote><p>Third-party quotation</p></blockquote>"
        "<p>The investigation does not prejudge its outcome.</p><p>Email press@example.org</p>"
    )
    result = probe.article(value, SOURCE, NOW)
    assert "does not prejudge" in result["body"]
    assert all(v not in result["body"] for v in ("A Person", "quotation", "@"))


def test_download_captures_usable_text_and_receipt():
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload()))
    ) as client:
        result = probe.download(client, SOURCE, NOW)
    assert result["words"] >= 80
    assert result["bytes"] > len(result["body"])
    assert result["seconds"] >= 0
    assert result["downloaded_at"] == NOW.isoformat()
    assert len(result["body_sha256"]) == 64


@pytest.mark.parametrize(
    "field,value",
    [
        ("base_path", "/wrong"),
        ("title", "Wrong"),
        ("withdrawn_notice", "withdrawn"),
        ("first_published_at", "2027-01-01T00:00:00Z"),
    ],
)
def test_rejects_mismatched_withdrawn_or_future_evidence(field, value):
    doc = payload()
    doc[field] = value
    with pytest.raises(ValueError):
        probe.article(doc, SOURCE, NOW)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/government/news/example",
        "https://www.gov.uk/government/news/example?next=evil",
        "http://www.gov.uk/government/news/example",
    ],
)
def test_rejects_unapproved_url_before_network(url):
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("network used"))
    ) as client:
        with pytest.raises(ValueError, match="unapproved_url"):
            probe.download(client, dict(SOURCE, url=url), NOW)


@pytest.mark.parametrize("mode", ["redirect", "html", "oversized"])
def test_rejects_redirect_wrong_type_and_large_response(mode):
    def response(request):
        if mode == "redirect":
            return httpx.Response(302, headers={"location": "https://example.org"})
        if mode == "html":
            return httpx.Response(200, headers={"content-type": "text/html"}, text="paywall")
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=b" " * (probe.MAX_BYTES + 1)
        )

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        with pytest.raises((ValueError, httpx.HTTPStatusError)):
            probe.download(client, SOURCE, NOW)


def test_event_probe_checks_evidence_binding_and_rejects_invalid_choices():
    body = "Apple is in the news.\nGoogle made commitments.\nApple made commitments."
    request = event_request(body, short=True)
    payload = dict(
        model=request.body["model"],
        answers=[
            dict(name="action", type="choice", choice="commit"),
            dict(name="evidence", type="choice", choice="p2"),
            dict(name="Apple", type="predicate", probability=0.8),
            dict(name="Google", type="predicate", probability=0.1),
            dict(name="Nvidia", type="predicate", probability=0),
        ],
    )
    result = candidate(request, payload)
    assert result["companies"] == ["Apple"]
    assert local_citation(body, result) == "p3"
    assert local_citation(body, dict(result, companies=["Apple", "Google"])) == "none"
    payload["answers"][1]["choice"] = "p9"
    with pytest.raises(ValueError, match="Unsupported choice"):
        candidate(request, payload)


@pytest.mark.parametrize(
    "name,count",
    zip(
        ("sources", "holdout", "fresh", "validation", "blind", "lockbox"),
        (16, 8, 10, 10, 10, 10),
        strict=True,
    ),
)
def test_article_benchmark_separates_expected_answers_from_download_input(name, count):
    import csv

    with probe.SOURCES.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len({r["id"] for r in rows}) == len({r["url"] for r in rows}) == 64
    cohort = [r for r in rows if r["cohort"] == name]
    assert len(cohort) == count
    assert all(r["gold_action"] and r["gold_names"] and len(r["body_sha256"]) == 64 for r in cohort)
    for entry, original in zip(probe.sources(name), cohort, strict=True):
        assert entry == {k: original[k] for k in ("id", "url", "title", "company_hint")}
