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
    for suffix in ("coverage", "facts", "boundary", "support", "assessments"):
        conn.execute(text(f"GRANT SELECT ON discovery_read_{suffix} TO {role}"))
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    for table in (
        "projection_runs",
        "runtime_runs",
        "discovery_event_revisions",
        "discovery_assessments",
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
    cover_through(conn, day(11))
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
        args = {"as_of": day(11).isoformat(), "window": 10, **kwargs}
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


def test_pinned_coverage_includes_unpolled_members_and_requires_continuous_windows(conn):
    from news_agent.discovery.writer import capture

    approve(conn)
    get = reader(conn)
    before_activation = get("get_events", as_of=day(1).replace(hour=12))
    assert before_activation["coverage"]["screened"] == 0
    early = get("get_events", as_of=day(6))
    counts = early["coverage"]
    assert (counts["screened"], counts["verified"], counts["checked"]) == (12, 3, 1)
    assert "incomplete_coverage" in early["gaps"]
    assert get("get_companies", company="SIMB.A")["items"][0]["issuer"] == "B"
    early_theme = get("get_themes")
    assert early_theme["items"][0]["weekly_change"] is None
    for source in "ABC":
        gen = conn.scalar(
            text(
                "SELECT generation FROM discovery_checkpoints c "
                "JOIN discovery_source_policies p ON p.id=c.policy WHERE p.issuer=:source"
            ),
            dict(source=source),
        )
        capture(conn, source, [], now=day(15), start=day(1), expected=gen)
    later = get("get_themes")["items"][0]
    assert later["weekly_issuers"] == [2, 1]
    assert later["additions"] == ["B", "C"] and later["losses"] == ["A"]
    assert later["weekly_change"] == 1 and later["weekly_denominator"] == 3
    assert get("get_themes", read_pin=early_theme["read_pin"])["items"][0]["weekly_change"] is None


async def test_reopen_after_withdrawal_preserves_warning_and_scoped_corrections(conn):
    approve(conn)
    get = reader(conn)
    ref = get("get_events", issuer="B")["items"][0]["refs"][0]
    gen = conn.scalar(
        text(
            "SELECT generation FROM discovery_checkpoints c "
            "JOIN discovery_source_policies p ON p.id=c.policy WHERE p.issuer='B'"
        )
    )
    poll(conn, 3, expected=gen)
    role = restricted(conn)

    async def raw(tool, args):
        return get(tool, **args)

    req = ReportRequest(skill="research-followup", start=day(5), end=day(11), references=(ref,))
    result = await run_report(req, raw)
    assert "superseded" in result.text and "$12m" in result.text
    assert "withdrew" not in result.text
    current = await run_report(
        ReportRequest(skill="daily-research", start=day(11), end=day(13), baseline=day(11)), raw
    )
    assert current.text.startswith("Correction") and current.text.count("withdrew") == 1
    assert not current.items
    changes = get("get_changes", mode="corrections", theme=MECHANISM, baseline=day(11))
    assert any(row.get("withdrawn") for row in changes["corrections"])
    correction = changes["corrections"][0]
    assert "suspended" in correction["title"] and "three issuers" in correction["title"]
    reopened = get("search_evidence", mode="exact", references=correction["refs"])
    assert reopened["items"][0]["withdrawn"]
    assert ref in correction["refs"]
    assert any(row["current_warning"] == "superseded" for row in reopened["items"])
    assert not get("rank_research", target="themes")["items"]
    from news_agent.discovery.publication import revoke

    conn.execute(text("RESET ROLE"))
    revoke(conn, "B", day(14))
    conn.execute(text(f"SET LOCAL ROLE {role}"))
    denied = get("search_evidence", mode="exact", references=correction["refs"])
    assert denied["status"] == "unavailable" and denied["items"] == []


def test_suspension_receipt_does_not_attribute_a_later_withdrawal_to_owner_revert(conn):
    from news_agent.discovery.publication import owner_action

    approve(conn)
    owner_action(
        conn,
        owner=7,
        sender=7,
        chat=7,
        mechanism=MECHANISM,
        now=day(11),
        action="revert",
        expected=1,
    )
    gen = conn.scalar(
        text(
            "SELECT generation FROM discovery_checkpoints c "
            "JOIN discovery_source_policies p ON p.id=c.policy WHERE p.issuer='B'"
        )
    )
    poll(conn, 3, expected=gen)
    restricted(conn)
    correction = reader(conn)("get_changes", mode="corrections", theme=MECHANISM, baseline=day(10))[
        "corrections"
    ][0]
    assert correction["title"].endswith("Recheck prior evidence.")
    assert len(correction["refs"]) == 3


def test_discovery_only_company_hint_is_scoped_and_pinned(conn):
    restricted(conn)
    get = reader(conn)
    result = get("get_companies", company="simd")
    assert result["items"] == [] and result["subject_status"] == "discovery_only"
    assert "subject_status" not in get("get_companies", company="SIMD", theme="Other")
    assert "subject_status" not in read(
        conn,
        "get_companies",
        {"company": "SIMD"},
        cipher=Fernet(Fernet.generate_key()),
        clock=day(15),
        export=True,
    )
    assert "subject_status" not in get("get_companies", company="SIMA")
    assert "subject_status" not in get("get_companies", company="UNKNOWN")
    assert "subject_status" not in get("get_companies")
    assert "subject_status" not in get(
        "get_companies", company="SIMD", as_of=day(1).replace(hour=12)
    )


def test_suspension_receipt_keeps_causal_revision_after_later_correction(conn):
    approve(conn)
    gen = conn.scalar(
        text(
            "SELECT generation FROM discovery_checkpoints c "
            "JOIN discovery_source_policies p ON p.id=c.policy WHERE p.issuer='B'"
        )
    )
    gen, _ = poll(conn, 3, expected=gen)
    poll(
        conn,
        3,
        expected=gen,
        body="B withdrew optical production orders of $18m in Q2 2026.",
        published_at=day(13),
        observed_at=day(13),
    )
    restricted(conn)
    get = reader(conn)
    correction = get("get_changes", mode="corrections", theme=MECHANISM, baseline=day(11))[
        "corrections"
    ][0]
    assert "$12m" not in correction["title"] and "$18m" not in correction["title"]
    reopened = get("search_evidence", mode="exact", references=correction["refs"])
    assert "$12m" in reopened["items"][0]["excerpt"]
    assert reopened["items"][0]["current_warning"] == "superseded"


def test_ranked_theme_latest_development_uses_requested_window(conn):
    approve(conn)
    restricted(conn)
    get = reader(conn)
    theme = get("rank_research", target="themes", start=day(9), end=day(11))["items"][0]
    assert theme["latest_development"]["ticker"] == "SIMC"
    assert "commissioned" in theme["latest_development"]["excerpt"]
    assert theme["latest_development"]["refs"]
    # Approval is in this interval; all supporting events were observed earlier.
    theme = get("rank_research", target="themes", start=day(10), end=day(11))["items"][0]
    assert theme["latest_development"] is None


def test_pin_cannot_see_later_committed_approval_at_same_virtual_time(conn):
    from test_discovery_walkthrough_postgres import VOTE

    from news_agent.discovery.publication import prepare, replay_vote

    for i in range(3):
        poll(conn, i)
    get = reader(conn)
    original = get("get_themes", as_of=day(11))
    assert original["status"] == "partial" and original["items"] == []
    packet = prepare(conn, "optical", MECHANISM, day(10))
    assert replay_vote(conn, packet, VOTE, day(10)) == "approved"
    assert not get("get_themes", read_pin=original["read_pin"])["items"]
    assert len(get("get_themes", as_of=day(11))["items"]) == 1


def test_industry_denominator_is_frozen_including_silent_issuers(conn):
    from test_discovery_walkthrough_postgres import PACK, document

    from news_agent.alerts.decision import JevDecision, JevUsage
    from news_agent.alerts.openai_decision import OPENAI_DECISION_MODEL
    from news_agent.discovery.coverage import Policy, Roster
    from news_agent.discovery.publication import replay_assessment
    from news_agent.discovery.writer import capture, register

    companies = [dict(c, status="verified") for c in PACK["companies"][:5]]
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
        for i in "ABCDE"
    ]
    register(
        conn, Roster(version="five", effective=day(2), companies=companies, sources=sources), day(2)
    )
    checkpoints = {}
    for i, source in enumerate("ABCDE"):
        gen, _ = capture(conn, source, [document(i)] if i < 3 else [], start=day(4), now=day(12))
        checkpoints[source], _ = capture(conn, source, [], start=day(12), now=day(13), expected=gen)
    args = dict(target="industries", start=day(4), end=day(13))
    get = reader(conn)
    first = get("rank_research", **args)
    assert "insufficient_assessments" in first["gaps"] and not first["items"]
    scores = conn.execute(text("SELECT issuer,event_id FROM discovery_read_facts")).all()
    assert len(scores) == 3
    for issuer, event in scores:
        score = {"A": 0, "B": 3, "C": 2}[issuer]
        decision = JevDecision(
            delivery="ignore",
            confidence=0.8,
            materiality=score,
            event_type="earnings",
            reason_code="routine_update",
            sentiments={},
            provider="openai",
            model=OPENAI_DECISION_MODEL,
            attempts=1,
            usage=JevUsage(input_tokens=10, output_tokens=0, cost=0.0),
            probabilities={"materiality": {str(i): float(i == score) for i in range(4)}},
        )
        replay_assessment(conn, event, decision, day(14))
    restricted(conn)
    assert not get("rank_research", **args, read_pin=first["read_pin"])["items"]
    assert not get("rank_research", **args, as_of=day(13))["items"]
    item = get("rank_research", **args)["items"][0]
    assert item["material"] == 2 and item["checked"] == 5
    assert item["sort_keys"] == {"breadth": 0.4, "materiality": 3.0}
    assert not get("rank_research", **dict(args, start=day(3)))["items"]
    earlier = get("rank_research", **dict(args, end=day(13).replace(hour=15)))
    assert earlier["coverage"]["covered_period"] == 5 and earlier["items"] == [item]
    conn.execute(text("RESET ROLE"))
    for source, gen in checkpoints.items():
        capture(conn, source, [], start=day(1), now=day(15), expected=gen)
    restricted(conn)
    too_early = get("rank_research", target="industries", start=day(1), end=day(15))
    assert too_early["coverage"]["covered_period"] == 0 and not too_early["items"]
    assert "insufficient_industry_coverage" in too_early["gaps"]


def test_seven_dimensions_explain_only_frozen_evidence(conn):
    from news_agent.discovery.explanations import explain_selection

    approve(conn)
    cover_through(conn, day(11))
    restricted(conn)
    get = reader(conn)
    ranked = get("rank_research", target="companies", as_of=day(11), window=10)
    pin = ranked["read_pin"]
    themes = get("get_themes", read_pin=pin, window=10)
    opposition = get("search_evidence", issuer="B", mode="contrary", read_pin=pin, window=10)
    ids = [r["id"] for r in ranked["items"]]
    args = dict(selected=ids[0], displayed=tuple(ids[:2]))
    result = explain_selection(ranked, themes, opposition, **args)
    assert result["difference"] == "scale" and result["alternative"] == ids[2]
    assert len(result["dimensions"]) == 7 and not result["reassess"]
    assert result["dimensions"]["confirmation"]["value"] == 3
    assert len(result["dimensions"]["confirmation"]["refs"]) == 3
    assert result["dimensions"]["exposure"]["value"] == "supplier"
    for key in ("novelty", "materiality", "momentum", "attention", "contradiction"):
        assert result["dimensions"][key]["value"] is None
    with pytest.raises(ValueError, match="incompatible"):
        explain_selection(ranked, themes, dict(opposition, read_pin="wrong"), **args)
    with pytest.raises(ValueError, match="frozen"):
        explain_selection(ranked, themes, opposition, selected=ids[2], displayed=(ids[2],))
    assert ids == [r["id"] for r in ranked["items"]]


async def test_async_transaction_rejects_an_application_role():
    from sqlalchemy.ext.asyncio import create_async_engine
    from test_alert_storage_postgres import safe_url

    from news_agent.discovery.mcp_server import database_reader

    admin = create_async_engine(safe_url())
    role = "ds_async_" + uuid4().hex
    readonly = create_async_engine(safe_url(), connect_args={"server_settings": {"role": role}})
    cipher = Fernet(Fernet.generate_key())
    try:
        assert (await database_reader(admin, cipher)("get_events", {}))["status"] == "denied"
        async with admin.begin() as connection:
            await connection.execute(text(f"CREATE ROLE {role} NOLOGIN"))
            for suffix in ("boundary", "coverage", "facts", "support", "assessments"):
                await connection.execute(text(f"GRANT SELECT ON discovery_read_{suffix} TO {role}"))
        try:
            fetch = database_reader(readonly, cipher)
            answer = await fetch("get_events", {})
            assert answer["status"] == "partial" and "no_roster" in answer["gaps"]
            async with admin.begin() as connection:
                await connection.execute(text(f"GRANT SELECT ON discovery_receipts TO {role}"))
            assert (await fetch("get_events", {"read_pin": answer["read_pin"]}))[
                "status"
            ] == "denied"
        finally:
            await readonly.dispose()
            async with admin.begin() as connection:
                await connection.execute(text(f"DROP OWNED BY {role}"))
                await connection.execute(text(f"DROP ROLE {role}"))
    finally:
        await admin.dispose()


def test_old_pin_stays_locked_when_the_suspension_itself_loses_read_access(conn):
    from news_agent.discovery import models as db
    from news_agent.discovery.publication import owner_action

    approve(conn)
    get = reader(conn)
    original = get("get_themes", as_of=day(11))
    assert original["items"]
    owner_action(
        conn,
        owner=7,
        sender=7,
        chat=7,
        action="revert",
        expected=1,
        mechanism=MECHANISM,
        now=day(12),
    )
    # A restricted supporting reference removes the newer revision from the
    # projection. The earlier public records must still carry the current veto.
    expected = conn.scalar(
        text(
            "SELECT c.generation FROM discovery_checkpoints c JOIN discovery_source_policies p "
            "ON c.policy=p.id WHERE p.issuer='A'"
        )
    )
    poll(
        conn,
        0,
        commitment="D1",
        provider_key="D1",
        expected=expected,
        body="A shipped optical equipment for an additional site in a separate market in Q2 2026.",
        observed_at=day(13),
    )
    newer = conn.scalar(
        db.themes.select()
        .with_only_columns(db.themes.c.id)
        .where(db.themes.c.status == "suspended")
    )
    event = conn.scalar(
        db.events.select().with_only_columns(db.events.c.id).where(db.events.c.commitment == "D1")
    )
    conn.execute(
        db.support.insert().values(theme_id=newer, event_id=event, field="action", stance="support")
    )
    conn.execute(db.policies.update().where(db.policies.c.source == "A").values(quote_limit=60))
    restricted(conn)
    assert (
        conn.scalar(text("SELECT count(*) FROM discovery_read_support WHERE status='suspended'"))
        == 0
    )
    assert (
        conn.scalar(text("SELECT count(*) FROM discovery_read_support WHERE status='approved'"))
        == 3
    )
    assert not get("get_themes", read_pin=original["read_pin"])["items"]


def cover_through(conn, end):
    from news_agent.discovery.writer import capture

    for source in "ABC":
        gen = conn.scalar(
            text(
                "SELECT generation FROM discovery_checkpoints c "
                "JOIN discovery_source_policies p ON p.id=c.policy WHERE p.issuer=:source"
            ),
            dict(source=source),
        )
        capture(conn, source, [], start=day(1), now=end, expected=gen)


def test_empty_window_requires_complete_coverage_and_respects_original_pin(conn):
    approve(conn)
    get = reader(conn)
    scope = dict(start=day(11), end=day(15))
    prior = get("get_events", **scope)
    assert not prior["items"] and prior["status"] == "partial"
    assert prior["coverage"]["checked"] == 0
    assert prior["coverage"]["covered_period"] == 0
    cover_through(conn, day(15))
    complete = get("get_events", **scope)
    assert not complete["items"] and complete["status"] == "ok"
    assert complete["coverage"]["covered_period"] == 3
    assert get("get_events", read_pin=prior["read_pin"], **scope)["status"] == "partial"


def test_one_poll_per_company_does_not_establish_a_continuous_week(conn):
    approve(conn)
    get = reader(conn)
    partial = get("get_events", start=day(5), end=day(11))
    assert partial["coverage"]["checked"] == 3
    assert partial["coverage"]["covered_period"] == 0
    assert partial["status"] == "partial" and len(partial["items"]) == 3
    changes = get("get_changes", start=day(8), end=day(11), baseline=day(5))
    assert changes["period"]["start"] == day(5).isoformat()
    assert len(changes["items"]) == 3 and changes["status"] == "partial"


def test_covered_through_requires_contiguous_permitted_intervals_on_every_feed(conn):
    from news_agent.discovery.publication import revoke
    from news_agent.discovery.writer import capture

    get = reader(conn)
    scope = dict(start=day(5), end=day(11), as_of=day(11), baseline=day(5), mode="corrections")
    for source, until in zip("ABC", (8, 9, 10), strict=True):
        generation, _ = capture(conn, source, [], start=day(5), now=day(until))
    result = get("get_changes", **scope)
    assert result["status"] == "partial"
    assert result["coverage"]["covered_through"] == day(8).isoformat()
    # A hole in C cannot be concealed by choosing A's earlier end.
    capture(conn, "C", [], start=day(11).replace(hour=1), now=day(11), expected=generation)
    assert "covered_through" not in get("get_changes", **scope)["coverage"]
    pinned = dict(scope, read_pin=result["read_pin"])
    assert get("get_changes", **pinned)["coverage"] == result["coverage"]
    revoke(conn, "B", day(12))
    assert "covered_through" not in get("get_changes", **pinned)["coverage"]


async def test_late_withdrawal_overrides_a_case_in_the_covered_window(conn):
    from test_discovery_walkthrough_postgres import document

    from news_agent.discovery.reports import route_request
    from news_agent.discovery.writer import capture

    approve(conn)
    covered, received, now = (day(10).replace(minute=m) for m in (10, 12, 15))
    cover_through(conn, covered)
    checkpoint = conn.scalar(
        text(
            "SELECT generation FROM discovery_checkpoints c "
            "JOIN discovery_source_policies p ON p.id=c.policy WHERE p.issuer='B'"
        )
    )
    withdrawal = document(3).model_copy(update={"observed_at": received, "published_at": received})
    capture(conn, "B", [withdrawal], start=covered, now=received, expected=checkpoint)
    restricted(conn)
    get = reader(conn)

    async def raw(tool, args):
        return get(tool, **args)

    req = route_request("What changed today?", now)
    result = await run_report(req, raw)
    assert result.status == "complete" and not result.items
    assert "withdrew" in result.text and result.text.startswith("Correction")
    assert result.calls[1]["args"]["end"] == covered.isoformat()
    assert result.calls[0]["pin"] == result.calls[1]["pin"]
    for scope in ({"as_of": now}, {"trigger": "scheduled"}):
        fixed = await run_report(req.model_copy(update=scope), raw)
        assert fixed.status == "partial" and fixed.corrections == result.corrections
        assert len(fixed.calls) == 1


def test_old_archive_and_theme_links_do_not_exhaust_recent_event_scan(conn, monkeypatch):
    from news_agent.discovery import reads

    approve(conn)
    cover_through(conn, day(11))
    monkeypatch.setattr(reads, "CAP", 1)
    get = reader(conn)
    request = dict(start=day(10).replace(hour=0), end=day(11), as_of=day(11))
    recent = get("get_events", **request)
    assert recent["status"] == "ok"
    assert [r["issuer"] for r in recent["items"]] == ["C"]
    ref = recent["items"][0]["refs"][0]
    assert get("search_evidence", query="optical", **request)["items"] == recent["items"]
    assert get("search_evidence", mode="exact", references=[ref])["items"] == recent["items"]
    assert "bounded_scan" in get("get_events", start=day(5), end=day(11))["gaps"]


async def test_partial_period_keeps_second_page_of_corrections_without_ranking(conn):
    from test_discovery_walkthrough_postgres import document

    from news_agent.discovery.writer import capture

    docs = [
        document(3).model_copy(update={"provider_key": f"release-{n}", "commitment": f"order-{n}"})
        for n in range(6)
    ]
    for source in "ABC":
        capture(conn, source, docs if source == "B" else [], start=day(11), now=day(13))
    restricted(conn)
    get = reader(conn)

    async def raw(tool, args):
        return get(tool, **args)

    request = ReportRequest(skill="daily-research", start=day(11), end=day(14))
    report = await run_report(request, raw)
    assert report.status == "partial" and not report.items
    assert len(report.corrections) == 6
    assert [c["tool"] for c in report.calls] == ["get_changes", "get_changes"]
    assert report.calls[0]["pin"] == report.calls[1]["pin"]


@pytest.mark.parametrize("release_start", [3, 8])
def test_poll_success_cannot_cover_another_source_for_the_same_issuer(conn, release_start):
    from test_discovery_walkthrough_postgres import PACK

    from news_agent.discovery.coverage import Policy, Roster
    from news_agent.discovery.writer import capture, register

    feeds = [
        Policy(
            source=source,
            issuer="A",
            publisher="Fictional",
            host=source + ".invalid",
            path="/news/",
            rights_ref="fixture-only",
            valid_from=day(release_start if source == "releases" else 3),
            expires=day(3).replace(year=2099),
            uses={"fetch", "store", "index", "quote"},
            quote_limit=100,
        )
        for source in ("releases", "filings")
    ]
    register(
        conn,
        Roster(
            version="two-feeds",
            effective=day(3),
            companies=PACK["companies"][:1],
            sources=feeds,
        ),
        day(3),
    )
    get = reader(conn)
    args = dict(start=day(max(5, release_start)), end=day(11))
    gen, _ = capture(conn, "filings", [], start=day(1), now=day(7))
    if release_start == 8:
        assert get("get_events", start=day(5), end=day(7), as_of=day(7))["status"] == "ok"
    capture(conn, "filings", [], start=day(7), now=day(12), expected=gen)
    absent = get("get_events", **args)
    assert absent["status"] == "partial" and absent["coverage"]["covered_period"] == 0
    gen, _ = capture(conn, "releases", [], start=day(5), now=day(12), complete=False)
    failed = get("get_events", **args)
    assert failed["status"] == "partial" and failed["coverage"]["outages"] == 1
    assert "covered_through" not in failed["coverage"]
    capture(conn, "releases", [], start=day(5), now=day(13), expected=gen)
    assert get("get_events", **args)["status"] == "ok"
    assert get("get_events", **args, read_pin=failed["read_pin"])["status"] == "partial"
    if release_start == 8:
        mid = get("get_events", start=day(7), end=day(9))
        assert mid["coverage"]["outages"] == 0 and mid["coverage"]["checked"] == 1
        assert mid["status"] == "partial"  # The source mix changed during this window.
        assert "covered_through" not in mid["coverage"]
