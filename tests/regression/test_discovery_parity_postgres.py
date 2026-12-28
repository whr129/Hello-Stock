"""Independent reader oracles. Synthetic data and test-only changes roll back together."""

from datetime import timedelta
from statistics import median
from time import perf_counter

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from test_alert_storage_postgres import URL
from test_discovery_reader_postgres import cover_through, restricted
from test_discovery_walkthrough_postgres import MECHANISM, VOTE, approve, day, document
from test_discovery_walkthrough_postgres import conn as conn

from news_agent.discovery.mcp_server import build_server
from news_agent.discovery.publication import prepare, replay_vote
from news_agent.discovery.reads import TOOLS, read
from news_agent.discovery.reports import ReportRequest, run_report
from news_agent.discovery.writer import capture
from news_agent.evaluation.discovery.traces import Call, valid_pins

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated disposable PostgreSQL required")


async def test_no_snapshot_local_mcp_and_export_parity(conn):
    # The fixture uses safe_url(), a loopback-only database and a rollback-only transaction.
    assert conn.scalar(text("select current_database()")) == "news_agent_alert_tests"
    conn.execute(text("TRUNCATE projection_runs, discovery_outbox CASCADE"))
    assert not conn.scalar(text("SELECT count(*) FROM projection_runs"))
    assert not conn.scalar(text("SELECT count(*) FROM discovery_receipts"))
    approve(conn)
    cover_through(conn, day(11))
    role = restricted(conn)
    cipher = Fernet(Fernet.generate_key())
    timings = []

    async def actual(name, args):
        return read(conn, name, args, cipher=cipher, clock=day(15))

    server = build_server(actual)
    cases = (
        ("rank_research", {"target": "companies"}, 3),
        ("get_events", {}, 3),
        ("get_themes", {}, 1),
        ("get_companies", {"theme": MECHANISM}, 3),
        ("search_evidence", {"query": "optical"}, 3),
        ("get_timeline", {"company": "SIMB.A"}, 1),
        ("get_changes", {"baseline": day(5).isoformat()}, 3),
    )
    assert tuple(name for name, _, _ in cases) == TOOLS

    async def exercise():
        answers = []
        for name, kw, expected in cases:
            args = dict(as_of=day(11).isoformat(), window=10, limit=20, **kw)
            start = perf_counter()
            result = (await server.call_tool(name, args)).structured_content
            timings.append((perf_counter() - start) * 1000)
            assert result["status"] == "ok" and len(result["items"]) == expected
            assert all(row["refs"] for row in result["items"])
            for other in (
                await actual(name, args),
                read(conn, name, args, cipher=cipher, clock=day(15), export=True),
            ):
                assert result["items"] == other["items"]
                assert result["corrections"] == other["corrections"]
                assert result["coverage"] == other["coverage"]
            answers.append(result["items"])
        assert [x["issuer"] for x in answers[0]] == ["B", "A", "C"]
        assert answers[2][0]["independent_issuers"] == 3
        citation = answers[5][0]["refs"][0]
        assert answers[5][0]["attributes"]["amount"] == "12000000"

        async def sdk(name, args):
            return (await server.call_tool(name, args)).structured_content

        for skill, scope, path in (
            ("daily-research", {}, ["get_changes", "rank_research"]),
            ("weekly-review", {}, ["get_changes", "rank_research"]),
            ("theme-research", {"subject": MECHANISM}, ["get_themes", "get_companies"]),
            ("company-research", {"subject": "SIMB"}, ["get_companies", "get_timeline"]),
            ("research-followup", {"references": (citation,)}, ["search_evidence"]),
        ):
            request = ReportRequest(skill=skill, start=day(5), end=day(11), **scope)
            report = await run_report(request, sdk)
            assert report.status == "complete"
            calls = [Call.model_validate(row) for row in report.calls]
            assert [row.tool for row in calls] == path and valid_pins(calls)
            assert all(row.args["as_of"] == day(11).isoformat() for row in calls)
            assert citation in {ref for item in report.items for ref in item["refs"]}
            if skill in {"daily-research", "weekly-review"}:
                scheduled = await run_report(
                    request.model_copy(update={"trigger": "scheduled"}), sdk
                )
                assert report.text == scheduled.text
            answers.append(report.text)
        return answers

    expected = await exercise()
    conn.execute(text("RESET ROLE"))
    conn.execute(
        text("""
        INSERT INTO universe_versions (list_version,effective_at,source,currency,fingerprint)
        VALUES ('unrelated-v2-test',now(),'synthetic','USD','fixture')
    """)
    )
    conn.execute(
        text("""
        INSERT INTO projection_runs(cutoff,list_version,score_version,status,coverage,payload)
        VALUES (now(),'unrelated-v2-test','v2','complete','{}','{"unrelated": true}')
    """)
    )
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    assert expected == await exercise()
    print(f"SDK handlers n={len(timings)} p50={median(timings):.2f} p95={max(timings):.2f} ms")


@pytest.mark.parametrize("product", ["switchgear", "compression", "filtration"])
async def test_synthetic_new_product_without_a_ticker_in_the_request(conn, product):
    # Substitution checks generalization of the workflow only. No blind trial credit.
    for i in range(3):
        seed = document(i)
        doc = seed.model_copy(
            update={"product": product, "body": seed.body.replace("optical", product)}
        )
        at = doc.observed_at + timedelta(hours=1)
        capture(conn, doc.origin, [doc], now=at, start=at - timedelta(days=1))
    name = f"Volume demand for {product}"
    packet = prepare(conn, product, name, day(10))
    assert replay_vote(conn, packet, VOTE, day(10)) == "approved"
    cover_through(conn, day(11))
    restricted(conn)
    cipher = Fernet(Fernet.generate_key())

    async def actual(tool, args):
        return read(conn, tool, args, cipher=cipher, clock=day(15))

    report = await run_report(
        ReportRequest(skill="weekly-review", start=day(5), end=day(11)), actual
    )
    assert report.status == "complete" and len(report.items) == 1
    assert name in report.text and "3 independent issuers" in report.text
    assert "optical" not in report.text.casefold()
    assert len(report.items[0]["refs"]) == 3


def test_full_page_after_a_catch_up_burst(conn):
    seed = document(1)
    documents = [
        seed.model_copy(update=dict(commitment=f"order-{i}", provider_key=f"report-{i}"))
        for i in range(24)
    ]
    capture(conn, "B", documents, start=day(4), now=day(10))
    for source in ("A", "C"):
        capture(conn, source, [], start=day(4), now=day(10))
    cover_through(conn, day(11))
    restricted(conn)
    cipher = Fernet(Fernet.generate_key())
    durations = []
    for _ in range(20):
        start = perf_counter()
        batch = read(conn, "get_events", {"window": 10, "limit": 20}, cipher=cipher, clock=day(11))
        durations.append((perf_counter() - start) * 1000)
        assert batch["status"] == "ok" and len(batch["items"]) == 20
    rest = read(
        conn,
        "get_events",
        {"window": 10, "limit": 20, "read_pin": batch["read_pin"], "cursor": batch["next_cursor"]},
        cipher=cipher,
        clock=day(11),
    )
    assert len(rest["items"]) == 4 and not rest["next_cursor"]
    assert len({r["id"] for r in batch["items"] + rest["items"]}) == 24
    print(f"20-row page n=20 median={median(durations):.2f} p95={sorted(durations)[18]:.2f} ms")
