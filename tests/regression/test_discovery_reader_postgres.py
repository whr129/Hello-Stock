"""Use a real restricted role in an isolated transaction with no projection privileges."""

from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from test_alert_storage_postgres import URL
from test_discovery_walkthrough_postgres import MECHANISM, approve, day, poll
from test_discovery_walkthrough_postgres import conn as conn

from news_agent.discovery.mcp_server import build_server
from news_agent.discovery.reads import TOOLS, read
from news_agent.discovery.reports import ReportRequest, run_report

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


def restricted(conn):
    role = "ds_reader_" + uuid4().hex
    conn.execute(text(f"CREATE ROLE {role} NOLOGIN"))
    for suffix in ("coverage", "facts", "boundary", "support"):
        conn.execute(text(f"GRANT SELECT ON discovery_read_{suffix} TO {role}"))
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    for table in (
        "projection_runs",
        "runtime_runs",
        "discovery_event_revisions",
        "discovery_owner_actions",
        "discovery_reservations",
        "discovery_ratings",
        "discovery_passages",
        "discovery_outbox",
    ):
        assert not conn.scalar(
            text("SELECT has_table_privilege(:name, 'select')"), dict(name=table)
        )
    return role


def reader(conn):
    cipher = Fernet(Fernet.generate_key())
    return lambda tool, **opts: read(conn, tool, opts, cipher=cipher, clock=day(15))


async def test_seven_catalog_reads_and_both_triggers_without_snapshots(conn):
    approve(conn)
    restricted(conn)
    lookup = reader(conn)
    calls = []

    async def raw(tool, args):
        out = lookup(tool, **args)
        calls.append((tool, out["status"]))
        return out

    server = build_server(raw)
    assert {tool.name for tool in await server.list_tools()} == set(TOOLS)
    pin = None
    for name, kwargs in (
        ("rank_research", {"target": "companies"}),
        ("get_events", {}),
        ("get_themes", {}),
        ("get_companies", {"theme": MECHANISM}),
        ("search_evidence", {"query": "optical"}),
        ("get_timeline", {"company": "SIMB"}),
        ("get_changes", {"baseline": day(5).isoformat()}),
    ):
        args = {"as_of": day(11).isoformat(), **kwargs}
        if pin:
            args["read_pin"] = pin
        result = await server.call_tool(name, args)
        assert not result.is_error
        body = result.structured_content
        assert body["status"] == "ok", body
        assert body["items"] and body["items"][0]["refs"]
        pin = pin or body["read_pin"]
        assert body["read_pin"] == pin
        if name == "rank_research":
            assert body["items"][0]["issuer"] == "B"
            ref = body["items"][0]["refs"][0]
    assert calls == [(tool, "ok") for tool in TOOLS]
    for skill, kwargs in [
        ("daily-research", {}),
        ("weekly-review", {}),
        ("company-research", {"subject": "SIMB"}),
        ("theme-research", {"subject": MECHANISM}),
        ("research-followup", {"references": (ref,)}),
    ]:
        request = ReportRequest(skill=skill, start=day(5), end=day(11), **kwargs)
        report = await run_report(request, raw)
        assert report.status == "complete" and report.items, report
        assert 0 < len(report.calls) <= 5
        assert len({call["pin"] for call in report.calls}) == 1
        if skill in {"daily-research", "weekly-review"}:
            other = await run_report(request.model_copy(update={"trigger": "scheduled"}), raw)
            assert (report.items, report.text) == (other.items, other.text)
        if skill == "research-followup":
            assert "$12m" in report.text and "https://b.invalid/" in report.text


def test_pin_history_current_revocation_and_invalid_paging(conn):
    from news_agent.discovery.publication import revoke

    approve(conn)
    role = restricted(conn)
    get = reader(conn)
    first = get("get_events", limit=1, as_of=day(11))
    page = dict(limit=1, as_of=day(11), read_pin=first["read_pin"], cursor=first["next_cursor"])
    assert page["cursor"]
    assert get("get_events", issuer="A", **page)["status"] == "invalid"
    assert get("get_events", **page)["items"][0]["id"] != first["items"][0]["id"]
    assert get("get_events", limit=21)["status"] == "invalid"
    assert get("rank_research", target="companies", rank_by="novelty")["status"] == "invalid"
    assert get("get_events", read_pin="bad")["status"] == "invalid"
    assert get("get_events", read_pin=page["read_pin"], as_of=day(10))["status"] == "invalid"
    assert get("get_events", as_of=day(18))["status"] == "invalid"
    ref = get("search_evidence", issuer="B")["items"][0]["refs"][0]
    conn.execute(text("RESET ROLE"))
    expected = conn.scalar(
        text(
            "SELECT generation FROM discovery_checkpoints c "
            "JOIN discovery_source_policies p ON p.id=c.policy WHERE p.issuer='B'"
        )
    )
    poll(conn, 3, expected=expected)
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    assert not get("get_themes", read_pin=page["read_pin"])["items"]
    old = get("search_evidence", mode="exact", references=[ref], read_pin=page["read_pin"])
    assert (
        old["items"][0]["current_warning"] == "superseded" and "$12m" in old["items"][0]["excerpt"]
    )
    assert get("get_changes", baseline=day(11), mode="corrections")["corrections"]
    conn.execute(text("RESET ROLE"))
    revoke(conn, "B", day(14))
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    assert (
        get("search_evidence", mode="exact", references=[ref], read_pin=page["read_pin"])["status"]
        == "unavailable"
    )
    assert not get("search_evidence", issuer="B")["items"]
    assert not get("get_themes", read_pin=page["read_pin"])["items"]
