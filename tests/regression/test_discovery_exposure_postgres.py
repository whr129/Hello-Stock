"""Indirect exposure never implies a contract or authorizes a new theme vote."""

import pytest
from sqlalchemy import text
from test_alert_storage_postgres import URL
from test_discovery_reader_postgres import cover_through, reader, restricted
from test_discovery_walkthrough_postgres import MECHANISM, PACK, VOTE, approve, day, document, poll
from test_discovery_walkthrough_postgres import conn as conn

from news_agent.discovery.coverage import Policy, Roster
from news_agent.discovery.publication import prepare, replay_vote, revoke
from news_agent.discovery.reports import ReportRequest, run_report
from news_agent.discovery.writer import register

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
WINDOW = dict(as_of=day(11), start=day(5), end=day(11))


async def test_same_period_inference_links_two_dated_disclosures_and_obeys_revocation(conn):
    approve(conn)
    get = reader(conn)
    early = get("get_companies", theme=MECHANISM, issuer="B", **WINDOW)
    assert early["status"] == "partial" and early["items"][0]["indirect_path"] is None
    cover_through(conn, day(11))
    role = restricted(conn)
    result = get("rank_research", target="companies", **WINDOW)
    candidate = result["items"][0]
    assert candidate["issuer"] == "B"
    path = candidate["indirect_path"]
    assert path["basis"] == "inferred"
    assert (
        path["customer"] is path["contract"] is path["revenue_share"] is path["attention"] is None
    )
    assert path["supplier"]["refs"] == candidate["refs"]
    assert path["demand"]["issuer"] == "A" and path["demand"]["activity"] == "shipment"
    refs = path["supplier"]["refs"] + path["demand"]["refs"]
    citation = get("search_evidence", mode="exact", references=refs, read_pin=result["read_pin"])
    assert [f["published_at"] for f in citation["items"]] == [
        path["supplier"]["published_at"],
        path["demand"]["published_at"],
    ]

    async def raw(tool, args):
        return get(tool, **args)

    for skill in ("theme-research", "daily-research"):
        report = await run_report(
            ReportRequest(
                skill=skill,
                subject=MECHANISM if skill == "theme-research" else None,
                start=day(5),
                end=day(11),
            ),
            raw,
        )
        assert report.status == "complete"
        assert "Inferred supplier exposure" in report.text
        assert "No customer link is established" in report.text
        assert any(row["refs"] == refs for row in report.items)
    conn.execute(text("RESET ROLE"))
    revoke(conn, "A", day(12))
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    pinned = get("rank_research", target="companies", read_pin=result["read_pin"], **WINDOW)
    assert not pinned["items"]


@pytest.mark.parametrize(
    ("buyer", "seller", "expected"),
    [
        ("A placed optical orders in Q2 2026.", document(1).body, True),
        ("A placed optical orders in Q1 2026.", document(1).body, False),
        ("A placed optical orders in Q2 2026.", "B placed optical orders in Q2 2026.", False),
        ("A placed optical orders in Q2 2026.", "D received optical orders in Q2 2026.", False),
        (
            "A placed optical orders in Q2 2026.",
            "B received optical orders if funded in Q2 2026.",
            False,
        ),
    ],
)
def test_buyer_requires_own_supplier_disclosure_for_same_period(conn, buyer, seller, expected):
    companies = [dict(row) for row in PACK["companies"]]
    companies[0]["role"] = "buyer"
    sources = [
        Policy(
            source=i,
            issuer=i,
            publisher="Fictional " + i,
            host=f"{i.lower()}.invalid",
            path="/releases/",
            rights_ref="fixture",
            valid_from=day(2),
            expires=day(2).replace(year=2099),
            uses={"fetch", "store", "index", "quote", "model"},
            quote_limit=250,
        )
        for i in "ABC"
    ]
    roster = Roster(version="buyer", effective=day(2), companies=companies, sources=sources)
    register(conn, roster, day(2))
    for i, body in enumerate((buyer, seller, document(2).body)):
        poll(conn, i, body=body)
    packet = prepare(conn, "optical", MECHANISM, day(10))
    if not packet.eligibility.eligible:
        assert not expected
        return
    assert replay_vote(conn, packet, VOTE, day(10)) == "approved"
    cover_through(conn, day(11))
    get = reader(conn)
    result = get("get_companies", theme=MECHANISM, issuer="B", **WINDOW)
    path = result["items"][0]["indirect_path"]
    assert bool(path) == expected
    if expected:
        assert path["demand"]["activity"] == "purchase"
        assert path["contract"] is None


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("pattern", ["It is not true that\n{}.", "{}\nonly if the trial passed."])
def test_newline_does_not_erase_qualifiers_at_either_endpoint(conn, index, pattern):
    for i in range(3):
        body = document(i).body
        if i == index:
            body = pattern.format(body.rstrip("."))
        poll(conn, i, body=body)
    assert not prepare(conn, "optical", MECHANISM, day(10)).eligibility.eligible


@pytest.mark.parametrize("field", ["disclosed=false", "role='buyer'"])
def test_both_endpoints_require_matching_disclosures(conn, field):
    approve(conn)
    cover_through(conn, day(11))
    conn.execute(text(f"UPDATE discovery_theme_companies SET {field} WHERE issuer='A'"))
    result = reader(conn)("get_companies", theme=MECHANISM, issuer="B", **WINDOW)
    assert result["items"][0]["indirect_path"] is None


async def test_one_supplier_page_records_nested_citations_in_trace(conn):
    approve(conn)
    cover_through(conn, day(11))
    get = reader(conn)

    async def raw(tool, args):
        data = get(tool, **args)
        if tool == "rank_research":
            data["items"] = data["items"][:1]
        return data

    result = await run_report(ReportRequest(skill="daily-research", start=day(5), end=day(11)), raw)
    assert result.status == "complete" and len(result.items[0]["refs"]) == 2
    assert result.items[0]["refs"] == result.calls[-1]["refs"]
