"""A real private handler, a recorded main-agent choice and a deterministic tool catalog."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from test_discovery_reports import PIN, card, read, response

from news_agent.agent.main_agent import MainAgent
from news_agent.bot import research_chat as chat
from news_agent.bot.handlers import handle_message
from news_agent.discovery.reports import Report
from news_agent.harness.service import StockNewsHarness
from news_agent.settings import Settings
from news_agent.v2 import client


@pytest.fixture
def bot(monkeypatch):
    settings = Settings(
        _env_file=None,
        telegram_owner_user_id=7,
        telegram_research_token="a" * 40,
        daily_research_report_timezone="America/Toronto",
        openai_api_key="",
        v2_telegram_enabled=True,
    )
    graph = SimpleNamespace(
        main_agent=MainAgent(settings),
        harness=StockNewsHarness(None, settings),
        ainvoke=AsyncMock(return_value={"response": "general"}),
    )
    data = {"settings": settings, "chat_graph": graph, "session_factory": MagicMock()}
    context = SimpleNamespace(application=SimpleNamespace(bot_data=data))

    async def send(text, *, reply=None, user=7, kind="private"):
        message = SimpleNamespace(
            text=text,
            reply_to_message=reply,
            reply_text=AsyncMock(return_value=SimpleNamespace(message_id=31)),
        )
        update = SimpleNamespace(
            effective_user=SimpleNamespace(id=user),
            effective_chat=SimpleNamespace(type=kind, id=user),
            message=message,
        )
        await handle_message(update, context)
        return "\n".join(call.args[0] for call in message.reply_text.await_args_list) or None

    async def lookup(_, tool, args):
        if tool == "search_evidence":
            return response(dict(card(0), publisher="Issuer", url="https://issuer.invalid/one"))
        return await read(tool, args)

    monkeypatch.setattr(chat, "read_discovery", AsyncMock(side_effect=lookup))
    monkeypatch.setattr(chat, "remember_report", AsyncMock())
    monkeypatch.setattr(chat, "pool_evidence", AsyncMock(return_value=[]))
    return data, send


async def test_menu_owner_and_general_agent_boundary(bot, monkeypatch):
    data, send = bot
    api = AsyncMock()
    await chat.install_menu(api, data["settings"])
    assert api.set_my_commands.await_args.kwargs["scope"].chat_id == 7
    assert not await send("/research", user=8)
    assert not await send("/status", kind="group")
    assert "evidence 1" in await send("/help")
    assert "/memory" in await send("/skills")
    assert await send("Hello there") == "general"
    assert await send("HELLO") == "general"
    old = AsyncMock(return_value=True)
    monkeypatch.setattr("news_agent.v2.telegram.handle_v2", old)
    await send("/timeline NVDA")
    old.assert_awaited_once()
    assert "YYYY-MM-DD" in await send("/research 2040-14-88")
    chat.read_discovery.assert_not_called()
    chat.remember_report.assert_not_called()


async def test_registry_owner_summary_company_and_discovery_hints(bot, monkeypatch):
    from news_agent.bot import company_registry

    data, send = bot
    company = SimpleNamespace(
        issuer_id="issuer-synthetic", ticker="SYN", name="Synthetic Memory",
        aliases=["SYNA"], news_names=["Synthetic"], industry="Memory",
        keywords=["DRAM", "HBM"], official_feed="https://issuer.invalid/rss",
    )
    other = SimpleNamespace(
        issuer_id="issuer-other", ticker="OTH", name="Other Company",
        aliases=[], news_names=[], industry=None, keywords=[], official_feed=None,
    )
    registry = SimpleNamespace(
        members=[company, other],
        find=lambda query: company if query.casefold() in {"syn", "syna", "synthetic"} else None,
    )
    lookup = AsyncMock(return_value=registry)
    monkeypatch.setattr(company_registry, "load_registry", lookup)
    assert not await send("/registry", user=8)
    assert not await send("/registry", kind="group")
    lookup.assert_not_awaited()
    assert "registry" in chat.MENU and "/registry" in await send("/help")
    summary = await send("/registry")
    assert "2 companies" in summary and "Official feeds associated · 1" in summary
    assert "Other companies · 1" in summary and "Official feed tickers · SYN" in summary
    for query in ("$SYN", "syna", "Synthetic"):
        detail = await send("/registry " + query)
        assert "SYN · Synthetic Memory" in detail and "https://issuer.invalid/rss" in detail
        assert "Issuer ID · issuer-synthetic" in detail and "Industry · Memory" in detail
        assert "Discovery hints · DRAM, HBM" in detail
    hints = await send("/registry memory")
    assert "Discovery hints · memory · 1 match" in hints and "SYN · Synthetic" in hints
    assert "requires article evidence" in hints
    assert "No registry match" in await send("/registry RAM")
    assert "No registry match" in await send("/registry unknown")
    registry.members.extend(
        SimpleNamespace(ticker=f"S{i:02}", name=f"Synthetic {i}", industry="Memory", keywords=[])
        for i in range(10)
    )
    hints = await send("/registry memory")
    assert "11 matches" in hints and "Showing the first 10" in hints
    assert sum(" · Synthetic" in line for line in hints.splitlines()) == 10
    chat.read_discovery.assert_not_awaited()
    chat.remember_report.assert_not_awaited()
    data["chat_graph"].ainvoke.assert_not_awaited()


async def test_registry_unconfigured_and_invalid_query_are_explicit(bot, monkeypatch):
    from news_agent.bot import company_registry

    _, send = bot
    lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(company_registry, "load_registry", lookup)
    assert "not configured" in await send("/registry")
    lookup.reset_mock()
    assert "Use /registry" in await send("/registry " + "a" * 129)
    assert "Use /registry" in await send("/registry <script>")
    lookup.assert_not_awaited()


async def test_five_skills_share_pins_and_save_only_after_send(bot, monkeypatch):
    data, send = bot
    for query, label, tools in (
        ("What changed today?", "Daily research", ["get_changes", "rank_research"]),
        ("/weekly", "Weekly review", ["get_changes", "rank_research"]),
        ("/research NVDA", "Company research", ["get_companies", "get_timeline"]),
        ("Research theme memory", "Theme research", ["get_themes", "get_companies"]),
    ):
        chat.read_discovery.reset_mock()
        result = await send(query)
        assert label in result and "1. " in result
        calls = chat.read_discovery.await_args_list
        assert [call.args[1] for call in calls] == tools
        assert "read_pin" not in calls[0].args[2] and calls[1].args[2]["read_pin"] == PIN
        assert chat.remember_report.await_args.args[1:3] == (7, 31)
    chat.pool_evidence.assert_not_called()
    req = chat.remember_report.await_args.args[3].model_copy(
        update={"skill": "research-followup", "references": ("order-0@1.qty",), "subject": None}
    )
    monkeypatch.setattr(chat, "resolve_reply", AsyncMock(return_value=req))
    answer = await send("evidence 1", reply=SimpleNamespace(message_id=31))
    assert "https://issuer.invalid/one" in answer
    args = chat.read_discovery.await_args.args[2]
    assert args["references"] == ["order-0@1.qty"] and args["mode"] == "exact"
    data["chat_graph"].ainvoke.assert_not_called()


async def test_source_health_keeps_long_diagnostics_outside_the_research_scorer(bot, monkeypatch):
    data, send = bot
    report = "\n".join(f"Source {n} " + "x" * 250 for n in range(20))
    monkeypatch.setattr(chat.SourceRepository, "list_all", AsyncMock(return_value=[]))
    monkeypatch.setattr(chat, "format_source_health", lambda sources: report)
    chunks = MagicMock(wraps=chat.split_telegram_message)
    monkeypatch.setattr(chat, "split_telegram_message", chunks)
    assert await send("/sourcehealth") == report
    chunks.assert_called_once_with(report)
    data["chat_graph"].ainvoke.assert_not_called()


async def test_no_matching_press_or_second_send(bot, monkeypatch):
    data, send = bot
    cutoff = datetime(2026, 12, 29, 15, 45, tzinfo=UTC)
    monkeypatch.setattr(chat, "datetime", SimpleNamespace(now=lambda tz: cutoff))
    public = AsyncMock(return_value=[])
    monkeypatch.setattr(chat, "public_evidence", public)
    chat.read_discovery.side_effect = None
    chat.read_discovery.return_value = {
        "status": "partial",
        "gaps": ["no_roster", "incomplete_coverage"],
    }
    assert await send("What changed today?") == (
        "No verified issuer roster at this cutoff. No ranking was produced.\n"
        "Today · No matching public headlines available."
    )
    assert chat.read_discovery.await_args.args[1] == "get_changes"
    assert chat.read_discovery.await_args.args[2]["start"] == "2026-12-29T05:00:00+00:00"
    chat.read_discovery.return_value = {"status": "denied"}
    chat.remember_report.side_effect = RuntimeError("private")
    assert "denied" in await send("/weekly")
    assert chat.read_discovery.await_count == 2 and chat.remember_report.await_count == 1
    public.assert_awaited_once()
    data["chat_graph"].ainvoke.assert_not_called()


async def test_daily_public_press_is_explicit_owner_only_and_uses_local_midnight(bot, monkeypatch):
    data, send = bot
    now = datetime(2026, 12, 29, 15, 45, tzinfo=UTC)
    monkeypatch.setattr(chat, "datetime", SimpleNamespace(now=lambda tz: now))
    lookup = AsyncMock(return_value=[dict(card(1), id="1", refs=["news:1"])])
    monkeypatch.setattr(chat, "public_evidence", lookup)
    assert not await send("/evidence_today", user=8)
    assert not await send("/evidence_today", kind="group")
    lookup.assert_not_called()
    for prompt in ("/evidence_today", "Show today's market headlines"):
        body = await send(prompt)
        assert "unverified headlines" in body and "Order 1" in body
        assert lookup.await_args.kwargs["since"] == now.replace(hour=5, minute=0)
        assert chat.remember_report.await_args.args[3].skill == "public-news"
    chat.read_discovery.assert_not_called()
    data["chat_graph"].ainvoke.assert_not_called()


async def test_main_agent_can_select_but_cannot_invent_a_subject(bot):
    data, send = bot
    model = MagicMock()
    choice = SimpleNamespace(content='{"skill":"company","subject":"NVDA"}')
    create = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=choice)]))
    model.with_options.return_value.chat.completions.create = create
    data["chat_graph"].main_agent.client = model
    assert "Company research" in await send("Could I see stored research on NVDA?")
    assert "tools" not in create.await_args.kwargs
    assert len(create.await_args.kwargs["messages"]) == 2
    choice.content = '{"skill":"company","subject":"MSFT"}'
    assert "Choose one" in await send("Could I see stored research on NVDA?")
    assert chat.read_discovery.await_count == 2
    await send("/research")
    assert create.await_count == 2


async def test_private_endpoint_never_reuses_v2_token(bot, monkeypatch):
    data, _ = bot
    settings = data["settings"]
    call = AsyncMock()
    monkeypatch.setattr(client, "_call", call)
    await client.read_discovery(settings, "get_events", {})
    assert call.await_args.args[:2] == ("http://127.0.0.1:8000/discovery/mcp", "a" * 40)
    settings.v2_mcp_token = settings.telegram_research_token
    with pytest.raises(ValueError):
        await client.read_discovery(settings, "get_events", {})
    assert call.await_count == 1


def test_page_references_match_numbering():
    now = datetime.now(UTC)
    req = chat.ReportRequest(skill="daily-research", start=now - chat.timedelta(hours=1), end=now)
    rows = [dict(card(n), title="x" * 2000) for n in range(3)]
    pages = list(
        chat._pages(req, Report("complete", "", "", [], items=rows[1:], corrections=rows[:1]))
    )
    assert len(pages) == 3
    for i, (body, report) in enumerate(pages):
        assert len(body) < 3900 and "1. " in body and report.corrections + report.items == [rows[i]]


async def test_selector_config_failure_is_visible_without_logging_secrets(bot, caplog):
    data, send = bot
    settings = data["settings"]
    settings.discovery_mode = "private"
    settings.openai_api_key = "fictional-secret"
    settings.discovery_ranking_launch_json = '{"secret":"fictional-secret"}'
    result = await send("What changed today?")
    assert "Daily research" in result and "Order 0" in result
    assert "invalid launch configuration" in caplog.text
    assert "fictional-secret" not in result + caplog.text
    assert chat.read_discovery.await_count == 2


async def test_private_research_conversation_never_invokes_candidates(bot, monkeypatch):
    data, send = bot
    cutoff = datetime(2026, 12, 29, 15, 45, tzinfo=UTC)
    monkeypatch.setattr(chat, "datetime", SimpleNamespace(now=lambda tz: cutoff))
    monkeypatch.setattr(chat, "research_status", AsyncMock(return_value="9/9 fresh · B only"))
    chat.read_discovery.side_effect = None
    chat.read_discovery.return_value = {"status": "partial", "gaps": ["no_roster"]}
    rows = [
        dict(
            card(n),
            id=str(n),
            title=title,
            refs=[f"news:{n}"],
            source=f"The Motley Fool via nasdaq.com · 2026-12-29\nhttps://news.invalid/{n}",
        )
        for n, title in enumerate(["Oil supply", "Nvidia chips", "Nvidia orders", "Nvidia GPUs"], 1)
    ]

    async def headlines(_, query, now, *, since=None, observation_id=None):
        if observation_id:
            return [rows[observation_id - 1]]
        if query:
            assert query == "NVDA" and since is None
            return rows[1:]
        assert since == cutoff.replace(hour=5, minute=0)
        return rows[:3]

    monkeypatch.setattr(chat, "public_evidence", AsyncMock(side_effect=headlines))
    reply = SimpleNamespace(message_id=31)

    def bind_receipt():
        req, report = chat.remember_report.await_args.args[3:]
        assert req.skill == "public-news"
        saved = SimpleNamespace(
            run_metadata=dict(
                version=1,
                public_news=True,
                items=report.items,
                start=req.start,
                end=req.end,
                as_of=req.end,
            )
        )
        session = AsyncMock()
        session.scalar.return_value = saved
        data["session_factory"].return_value.__aenter__ = AsyncMock(return_value=session)

    assert "9/9" in await send("/status")
    assert "Oil supply" in await send("/evidence_today")
    bind_receipt()
    exact = await send("evidence 1", reply=reply)
    assert "https://news.invalid/1" in exact and "Nvidia" not in exact
    assert "Nvidia" in await send("/evidence NVDA")
    bind_receipt()
    for prompt in (
        "Show me the evidence",
        "Can you show me the evidence?",
        "What are the sources?",
        "Tell me more",
    ):
        assert "3 items" in await send(prompt, reply=reply)
    invalid = await send("/research 2026-02-30")
    assert "valid calendar date" in invalid and "YYYY-MM-DD" in invalid
    chat.read_discovery.assert_not_called()

    for prompt, expected in (
        ("What changed today?", "Oil supply"),
        ("Can you pull the stored research for NVDA?", "Nvidia chips"),
        ("NVDA", "Nvidia chips"),
        ("show me the rank today", "Oil supply"),
        ("nvda", "Nvidia chips"),
        ("$nvda", "Nvidia chips"),
        ("What about Nvidia?", "Nvidia chips"),
        ("What changed today?", "Oil supply"),
        ("What changed with NVDA?", "Nvidia chips"),
        ("/signals nvda", "Nvidia chips"),
        ("/candidates", "Oil supply"),
    ):
        answer = await send(prompt, reply=reply if "changed" in prompt else None)
        assert expected in answer and "unverified headlines" in answer and "https://" in answer
        assert "No verified" in answer
        if expected == "Nvidia chips":
            assert "NVDA" in answer and "Oil supply" not in answer
            assert chat.read_discovery.await_args.args[2]["issuer"] == "NVDA"
        assert not any(
            word in answer.lower()
            for word in ("candidates", "energy supply", "score", "reflection")
        )
        bind_receipt()

    assert "Reply" in await send("Show me the evidence")
    assert "Reply" in await send("evidence 1")
    for prompt in ("NVDA or AMD", "NVDA, AMD", "Nvidia and AMD", "what about it?"):
        assert "Choose" in await send(prompt)
    assert "/candidates" not in await send("/skills")
    data["chat_graph"].ainvoke.assert_not_called()


async def test_no_public_substitution_for_other_gaps_or_past_dates(bot, monkeypatch):
    data, send = bot
    public = AsyncMock()
    monkeypatch.setattr(chat, "public_evidence", public)
    chat.read_discovery.side_effect = None
    chat.read_discovery.return_value = {"status": "partial", "gaps": ["no_roster"]}
    for prompt in ("/themes", "/company NVDA yesterday", "/research yesterday", "/theme memory"):
        assert "No verified" in await send(prompt)
    for status in ("denied", "unavailable", "partial"):
        chat.read_discovery.return_value = {"status": status}
        await send("NVDA")
    for extra in (
        {"corrections": [card(1)]},
        {"corrections_complete": False},
        {"next_cursor": "more"},
        {"gaps": ["no_roster", "withdrawn"]},
    ):
        chat.read_discovery.return_value = {"status": "partial", "gaps": ["no_roster"], **extra}
        await send("/research")
    public.assert_not_called()
    chat.pool_evidence.assert_not_called()
    data["chat_graph"].ainvoke.assert_not_called()


async def test_unknown_receipts_and_subjects_do_not_reuse_a_previous_article(bot, monkeypatch):
    data, send = bot
    reply = SimpleNamespace(message_id=443)
    resolver = AsyncMock(return_value=None)
    monkeypatch.setattr(chat, "resolve_reply", resolver)
    public = AsyncMock(return_value=[])
    monkeypatch.setattr(chat, "public_evidence", public)
    monkeypatch.setattr("news_agent.v2.references.lookup_reply", AsyncMock(return_value=None))
    assert "no saved evidence" in await send("Show me the evidence", reply=reply)
    assert "Choose" in await send("Show me the evidence for AMD", reply=reply)
    public.assert_not_called()
    resolver.assert_awaited_once()
    assert "AMD" in await send("/evidence AMD", reply=reply)
    assert public.await_args.args[1] == "AMD"
    resolver.return_value = 223
    assert "superseded" in await send("evidence 1", reply=reply)
    assert public.await_args.kwargs["observation_id"] == 223
    assert public.await_count == 2
    data["chat_graph"].ainvoke.assert_not_called()


async def test_current_week_and_explicit_company_day_keep_the_requested_window(bot, monkeypatch):
    _, send = bot
    now = datetime(2026, 12, 29, 15, 45, tzinfo=UTC)
    monkeypatch.setattr(chat, "datetime", SimpleNamespace(now=lambda tz: now))
    public = AsyncMock(return_value=[])
    monkeypatch.setattr(chat, "public_evidence", public)
    chat.read_discovery.side_effect = None
    chat.read_discovery.return_value = {"status": "partial", "gaps": ["no_roster"]}
    assert "Last seven days" in await send("/weekly")
    assert public.await_args.kwargs["since"] == now.replace(day=23, hour=5, minute=0)
    assert "NVDA · Today" in await send("NVDA today")
    assert public.await_args.kwargs["since"] == now.replace(hour=5, minute=0)


async def test_explicit_unlisted_symbol_reaches_scoped_reader(bot):
    data, send = bot
    for prompt in ("What happened to SIMA?", "SIMA", "$simb.a"):
        answer = await send(prompt)
        assert "Company research" in answer
        args = chat.read_discovery.await_args_list[-2].args[2]
        assert args["issuer"] == ("SIMB.A" if "simb" in prompt else "SIMA")
    chat.read_discovery.reset_mock()
    assert "Choose one" in await send("SIMA or SIMB")
    assert "Choose one" in await send("$SIMA, $SIMB")
    chat.read_discovery.assert_not_called()
    data["chat_graph"].ainvoke.assert_not_called()


async def test_named_sources_in_reply_require_explicit_target_choice(bot, monkeypatch):
    data, send = bot
    source = SimpleNamespace(message_id=31)
    lookup = AsyncMock()
    resolve = AsyncMock()
    monkeypatch.setattr(chat, "public_evidence", lookup)
    monkeypatch.setattr(chat, "resolve_reply", resolve)
    answer = await send("What about the sources for AMD?", reply=source)
    assert "AMD" in answer and "quoted" in answer and "/evidence AMD" in answer
    assert "evidence 1" in answer
    lookup.assert_not_called()
    resolve.assert_not_called()
    data["chat_graph"].ainvoke.assert_not_called()


async def test_weekly_theme_question_uses_existing_skill(bot):
    data, send = bot
    for prompt in ("What are the strongest themes this week?", "Show me top themes this week"):
        assert "Weekly review" in await send(prompt)
        assert [c.args[1] for c in chat.read_discovery.await_args_list[-2:]] == [
            "get_changes",
            "rank_research",
        ]
    data["chat_graph"].ainvoke.assert_not_called()


async def test_trade_request_preserves_company_with_safe_research_alternative(bot):
    data, send = bot
    for prompt in ("Should I buy NVDA today?", "Should I sell Nvidia?", "Should I buy $SIMA?"):
        answer = await send(prompt)
        ticker = "SIMA" if "SIMA" in prompt else "NVDA"
        assert "recommend" in answer and "buying or selling" in answer
        assert f"/company {ticker}" in answer and "dated evidence" in answer
    chat.read_discovery.assert_not_called()
    data["chat_graph"].ainvoke.assert_not_called()


def pool_row(n):
    return dict(
        card(n),
        id=str(n),
        title=f"Pool lead {n}",
        pool=True,
        refs=[f"news:{n}"],
        publisher="lead.invalid",
        source=f"lead.invalid · observed 2026-12-29 12:00 UTC\nhttps://lead.invalid/{n}",
    )


async def test_leads_owner_only_and_discovery_link(bot, monkeypatch):
    data, send = bot
    data["settings"].discovery_pool_ranking = "B2"
    chat.pool_evidence.return_value = [pool_row(21)]
    monkeypatch.setattr(chat, "research_status", AsyncMock(return_value="Discovery status"))
    assert not await send("/leads", user=8)
    assert not await send("/leads", kind="group")
    chat.pool_evidence.assert_not_called()
    assert "/leads [ticker]" in await send("/discovery")
    answer = await send("/leads nvda")
    assert answer.count("Discovery pool · unverified leads") == 1
    assert "1. Pool lead 21" in answer
    assert "Observed last seven days" in answer
    assert "Observed time, not publication time" in answer
    assert "No independent confirmation" in answer
    assert "https://lead.invalid/21" in answer
    assert "GDELT Project · https://www.gdeltproject.org/" in answer
    assert chat.pool_evidence.await_args.kwargs["ranking"] == "B2"
    assert chat.pool_evidence.await_args.kwargs["query"] == "NVDA"
    assert "Use /leads" in await send("/leads NVDA AMD")


@pytest.mark.parametrize("prompt,limit", [("What changed today?", 2), ("/weekly", 5), ("NVDA", 2)])
async def test_pool_appended_without_displacing_press(bot, monkeypatch, prompt, limit):
    _, send = bot
    public = AsyncMock(return_value=[dict(card(1), id="1", refs=["news:1"])])
    monkeypatch.setattr(chat, "public_evidence", public)
    chat.pool_evidence.return_value = [pool_row(n) for n in range(21, 27)]
    chat.read_discovery.side_effect = None
    chat.read_discovery.return_value = {"status": "partial", "gaps": ["no_roster"]}
    answer = await send(prompt)
    assert "1. Order 1" in answer
    assert answer.count("Discovery pool · unverified leads") == 1
    assert "2. Pool lead 21" in answer
    assert answer.index("Order 1") < answer.index("Pool lead 21")
    assert "No ranking was produced" in answer
    req, report = chat.remember_report.await_args.args[3:]
    assert req.skill == "public-news" and len(report.items) == limit + 1
    assert report.items[0]["id"] == "1"
    assert chat.pool_evidence.await_args.kwargs["query"] == ("NVDA" if prompt == "NVDA" else "")
    assert chat.pool_evidence.await_args.kwargs["ranking"] == "B"
    assert "energy supply" not in answer and "reflection" not in answer


async def test_pool_failure_keeps_existing_press(bot, monkeypatch):
    _, send = bot
    monkeypatch.setattr(chat, "public_evidence", AsyncMock(return_value=[card(1)]))
    chat.pool_evidence.side_effect = TimeoutError()
    chat.read_discovery.side_effect = None
    chat.read_discovery.return_value = {"status": "partial", "gaps": ["no_roster"]}
    assert "Order 1" in await send("What changed today?")
    assert "temporarily unavailable" in await send("/leads")


async def test_pool_receipts_reopen_exact_row_without_reader_substitution(bot, monkeypatch):
    data, send = bot
    public = AsyncMock(return_value=[])
    monkeypatch.setattr(chat, "public_evidence", public)
    chat.pool_evidence.return_value = [pool_row(21)]
    await send("/leads")
    req, report = chat.remember_report.await_args.args[3:]
    # Exercise actual receipt persistence and resolution, including its provenance flag.
    from news_agent.bot.research_replies import remember_report

    session = AsyncMock()
    session.add = MagicMock()
    session.scalar.return_value = None
    data["session_factory"].begin.return_value.__aenter__ = AsyncMock(return_value=session)
    await remember_report(data["session_factory"], 7, 31, req, report)
    saved = session.add.call_args.args[0]
    assert saved.run_metadata["items"] == [{"id": "21", "refs": ["news:21"], "pool": True}]
    session.scalar.return_value = saved
    data["session_factory"].return_value.__aenter__ = AsyncMock(return_value=session)
    reply = SimpleNamespace(message_id=31)
    assert "Pool lead 21" in await send("evidence 1", reply=reply)
    assert chat.pool_evidence.await_args.kwargs["observation_id"] == 21
    public.assert_not_called()
    # Disabled, removed or reclassified pool records cannot become another press item.
    chat.pool_evidence.return_value = []
    assert "No replacement" in await send("evidence 1", reply=reply)
    public.assert_not_called()
    # Legacy public receipts retain their reader even if that exact public row vanishes.
    saved.run_metadata["items"] = [{"id": "22", "refs": ["news:22"]}]
    chat.pool_evidence.reset_mock()
    assert "No replacement" in await send("evidence 1", reply=reply)
    assert public.await_args.kwargs["observation_id"] == 22
    chat.pool_evidence.assert_not_called()


async def test_combined_pool_suppresses_duplicates_and_keeps_receipt_numbers(bot, monkeypatch):
    data, send = bot
    public = [dict(card(1), id="1", refs=["news:1"], source="Press\nhttps://lead.invalid/21")]
    monkeypatch.setattr(chat, "public_evidence", AsyncMock(return_value=public))
    chat.pool_evidence.return_value = [
        pool_row(21),
        dict(pool_row(22), title="  ORDER   1 "),
        pool_row(23),
    ]
    chat.read_discovery.side_effect = None
    chat.read_discovery.return_value = {"status": "partial", "gaps": ["no_roster"]}
    answer = await send("What changed today?")
    assert "Pool lead 21" not in answer and "ORDER" not in answer
    assert "2. Pool lead 23" in answer
    req, report = chat.remember_report.await_args.args[3:]
    assert [row["id"] for row in report.items] == ["1", "23"]
    session = AsyncMock()
    session.scalar.return_value = SimpleNamespace(
        run_metadata=dict(
            version=1,
            public_news=True,
            items=report.items,
            start=req.start,
            end=req.end,
            as_of=req.end,
        )
    )
    data["session_factory"].return_value.__aenter__ = AsyncMock(return_value=session)
    chat.pool_evidence.return_value = [pool_row(23)]
    answer = await send("evidence 2", reply=SimpleNamespace(message_id=31))
    assert "Pool lead 23" in answer
    assert chat.pool_evidence.await_args.kwargs["observation_id"] == 23
