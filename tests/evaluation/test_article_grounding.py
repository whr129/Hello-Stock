"""Offline regressions. No publisher requests or model calls."""

from hashlib import sha256

import publisher_probe as probe
import pytest

from news_agent.discovery.article_events import company_mentions, ground, resolve_parties


def test_only_collapse_declared_aliases_and_exclude_non_party_labels():
    names = ["Red Rock", "RR", "East", "West", "Red Rock Marketplace", "Sky", "IT"]
    body = (
        "The Inquiry Tribunal (IT) found Red Rock (RR) had a “Sky” agreement "
        "with East and West covering its retail platform Red Rock Marketplace."
    )
    assert resolve_parties(body, names) == ["RR", "East", "West"]
    assert resolve_parties("RR bought Red Rock from West.", names[:2]) == names[:2]
    assert ground("The board is requiring that RR sell West.", "require", ["RR", "West"])
    assert ground("The regulator launched parallel probes into RR.", "investigate", ["RR"])


@pytest.mark.parametrize(
    ("body", "action", "names"),
    [
        ("The regulator fined Acme. Orion commented on the ruling.", "require", ["Orion"]),
        ("The CMA will impose a fine on Acme.", "require", ["Acme"]),
        ("Acme hasn't committed to the changes.", "commit", ["Acme"]),
        ("The deal for Acme was not cleared.", "clear", ["Acme"]),
        ("The regulator previously fined Acme.", "require", ["Acme"]),
        ("The regulator fined Acme in March 2018.", "require", ["Acme"]),
        ("Acme offered to sign undertakings.", "commit", ["Acme"]),
        ("Officials would oversee commitments from Acme.", "commit", ["Acme"]),
        ("Acme may proceed if it signs commitments.", "commit", ["Acme"]),
        ("The board is considering clearing Acme's merger.", "clear", ["Acme"]),
        ("No order was imposed on Acme.", "require", ["Acme"]),
        ("If Acme is fined, it will appeal.", "require", ["Acme"]),
        ("A regulator has not launched an investigation into Acme.", "investigate", ["Acme"]),
        ("The regulator fined Bright Acme.", "require", ["Bright Acme", "Acme"]),
        (
            "The CMA cleared the merger between Acme and Orion.\n"
            "Acme proposed a different deal for Beta.",
            "clear",
            ["Acme", "Beta"],
        ),
    ],
)
def test_does_not_link_unrelated_or_unconfirmed_actions(body, action, names):
    assert ground(body, action, names) is None


def test_company_hypotheses_and_local_evidence():
    text = "Publishers will respond. The regulator blocked bluebird’s acquisition of Orbit PLC."
    assert set(company_mentions(text)) == {"bluebird", "Orbit"}
    assert ground(text, "require", ["bluebird", "Orbit"]).paragraphs == (1,)
    assert ground("The board clears Acme / Beta merger.", "clear", ["Acme", "Beta"])
    assert ground("Acme must unwind its purchase of Beta.", "require", ["Acme", "Beta"])
    assert ground(
        "The CMA has launched an investigation into Acme following concerns "
        "that fees may not have been disclosed.",
        "investigate",
        ["Acme"],
    )
    assert ground(
        "An unrelated notice.\nThe regulator fined Orbit.", "require", ["Orbit"]
    ).paragraphs == (2,)
    assert ground(
        "The merger to buy Nova without streaming rights cleared by CMA\n"
        "Lumen acquiring rights instead of Vera addresses concerns",
        "clear",
        ["Nova", "Lumen", "Vera"],
    ).paragraphs == (1, 2)


def test_robots_and_redirects(monkeypatch):
    url = "https://example.org/news/item"
    row = dict(host="example.org", id="x", url_hash=sha256(url.encode()).hexdigest())
    calls = []

    def get(host, target, limit):
        calls.append(target)
        return responses.pop(0)

    monkeypatch.setattr(probe, "get", get)
    monkeypatch.setattr(probe, "sleep", lambda _: None)
    responses = [
        (200, "text/plain", b"User-agent: *\nDisallow: /*/item$", ""),
        (403, "", b"", ""),
        (404, "", b"", ""),
        (302, "", b"", ""),
    ]
    for expected in ("robots_excluded", "robots_unconfirmed", "redirect"):
        assert probe.probe((row, url))["status"] == expected
    assert probe.probe((row, url + "x"))["status"] == "robots_ValueError"
    assert calls == ["/robots.txt"] * 3 + ["/news/item"]


def test_retrieval_screen():
    title = "A fictional headline"
    html = f'<h1>{title}</h1><meta property="article:published_time" content="2026-12-10">'
    body = "".join(f"<p>{i}{'word ' * 40}</p>" for i in range(3))

    def check(source, name=title):
        return probe.measure(source, name, "2026-12-12")

    assert check(html + body)["age_days"] == 2
    assert check(html + body)["status"] == "readable"
    assert check(html + body + "Subscribe to continue reading")["status"] == "restricted"
    assert check(html + body, "Unrelated sports story")["status"] == "different_title"
    assert check(html + f"<footer>{body}</footer>")["status"] == "thin"


def test_dynamic_question_binds_only_sent_names_and_checks_absent_control():
    from article_events import expanded_candidate, expanded_request

    request = expanded_request("The CMA fined Orbit. Orbit will appeal.", short=True)
    answers = [
        dict(name="action", type="choice", choice="require"),
        dict(name="c0", type="predicate", probability=0.97),
        dict(name="Nvidia", type="predicate", probability=0.03),
    ]
    payload = dict(model=request.body["model"], answers=answers)
    assert expanded_candidate(request, payload) == {"action": "require", "companies": ["Orbit"]}
    answers[1]["name"] = "c1"
    with pytest.raises(ValueError, match="Missing"):
        expanded_candidate(request, payload)


def test_no_double_billing_or_partial_credit_in_frozen_results():
    import csv
    from decimal import Decimal

    from importance_comparison import REPORTS

    def rows(name):
        with (REPORTS / f"{name}-20261231.csv").open() as stream:
            return list(csv.DictReader(stream))

    headlines = rows("headline-attribution")
    downloads = rows("publisher-downloads")
    events = rows("event-grounding")
    assert len(downloads) == len({r["host"] for r in downloads}) == 368
    assert {r["id"] for r in downloads} <= {
        r["id"] for r in headlines if r["before_selected"] == "1"
    }
    assert sum(r["status"] == "readable" for r in downloads) == 250
    assert sum(int(r["after_selected"]) for r in headlines) == 488
    assert sum(int(r["after_selected"]) * int(r["useful"]) for r in headlines) == 409
    calls = [r for r in events if r["source_call"] == "live"]
    assert len(calls) == len({r["request_sha256"] for r in calls}) == 274
    assert len({r["request_sha256"] for r in headlines if r["request_sha256"]}) == 963
    assert sum(Decimal(r["cost_usd"]) for r in calls + headlines) == Decimal("0.0814639")
    for r in events:
        match = r["names"] == r["gold_names"] and r["action"] == r["gold_action"]
        refs = (r["gold_singles"] + "|" + r["gold_pairs"]).split("|")
        assert int(r["linked_ok"]) == int(bool(match and r["cited"] and r["cited"] in refs))
    for version, total in (("old", 21), ("new", 36)):
        group = [r for r in events if r["variant"] == version and r["mode"] == "five"]
        assert len(group) == len({r["id"] for r in group}) == 64
        assert sum(int(r["linked_ok"]) for r in group) == total
