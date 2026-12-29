"""Fictional releases through real enrollment, capture, approval and Telegram reads."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import httpx2
import pytest
import test_discovery_proposals_postgres as votes
from cryptography.fernet import Fernet
from sqlalchemy import literal, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_alert_storage_postgres import URL, safe_url
from test_discovery_reader_postgres import restricted

from news_agent.agent.main_agent import MainAgent
from news_agent.alerts.openai_decision import OPENAI_DECISION_MODEL
from news_agent.bot import research_chat
from news_agent.bot.handlers import handle_message
from news_agent.discovery import models as db
from news_agent.discovery import runtime
from news_agent.discovery.automatic_approval import approval_cycle
from news_agent.discovery.coverage import Company, Policy, Roster
from news_agent.discovery.inventory import Edition, Inventory, reconcile
from news_agent.discovery.mcp_server import build_app
from news_agent.discovery.reads import read
from news_agent.discovery.writer import fingerprint
from news_agent.settings import Settings
from news_agent.v2.issuer_feeds import _capture_release, issuer_source
from news_agent.v2.pilot_sources import ISSUER_FEEDS

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
START = datetime(2026, 5, 10, tzinfo=UTC)
CAPTURE = START + timedelta(hours=16)
TICKERS = ("AMD", "INTC", "KLAC", "MCHP")


@pytest.mark.parametrize("count", [3, 4])
async def test_real_capture_to_approved_daily_and_exact_reply_then_withdrawal(monkeypatch, count):
    # Recorded time and votes only. All outer-transaction writes are rolled back.
    now = CAPTURE
    monkeypatch.setattr(
        runtime, "func", SimpleNamespace(clock_timestamp=lambda: literal(now), max=runtime.func.max)
    )
    monkeypatch.setattr(research_chat, "datetime", SimpleNamespace(now=lambda tz: now))
    monkeypatch.setattr(votes, "PRODUCT", "optical")
    tickers = TICKERS[:count]
    respond = AsyncMock(side_effect=lambda req: votes.recorded(req, count=count))
    owner = uuid4().int % 1_000_000_000 + 1
    settings = Settings(
        _env_file=None,
        change_capture_enabled=True,
        issuer_feeds_enabled=True,
        discovery_mode="capture",
        discovery_capture_roster="daily-fixture",
        daily_research_report_timezone="UTC",
        telegram_owner_user_id=owner,
        telegram_research_token="d" * 40,
        openai_api_key="fictional-test-only",
    )
    policies, companies, bodies, urls = [], [], {}, {}
    for ticker in tickers:
        feed, path, issuer = ISSUER_FEEDS[ticker]
        host = urlsplit(feed).hostname
        policies.append(
            Policy(
                source=feed,
                issuer=issuer,
                publisher="Fictional " + ticker,
                host=host,
                path=path,
                rights_ref="fixture-only",
                valid_from=START - timedelta(days=1),
                expires=datetime(2099, 1, 1, tzinfo=UTC),
                uses={"fetch", "store", "index", "quote", "model"},
                quote_limit=250,
            )
        )
        companies.append(
            Company(
                issuer=issuer,
                ticker=ticker,
                name="Fictional " + ticker,
                role="supplier",
                industry="Optics",
                exchange="NASDAQ",
                domicile="US",
                operating=True,
                status="verified",
            )
        )
        bodies[ticker] = (
            f"{ticker} received optical order ID: {ticker}-101 of $20 million in Q1 2027."
        )
        urls[ticker] = "https://" + host + path + "1001/fictional"
    plan = runtime.Enrollment(
        product="optical",
        roster=Roster(
            version="daily-fixture",
            effective=START,
            companies=companies,
            sources=policies,
        ),
    )
    engine = create_async_engine(safe_url())
    try:
        async with engine.connect() as connection, connection.begin() as transaction:
            sessions = async_sessionmaker(connection, join_transaction_mode="create_savepoint")
            async with sessions.begin() as session:
                for ticker in tickers:
                    await issuer_source(session, ticker)
                await session.run_sync(runtime.enroll, plan, START)

            async def release(ticker, body):
                async with sessions.begin() as session:
                    source = await issuer_source(session, ticker)
                    await _capture_release(
                        session,
                        source,
                        ticker,
                        dict(
                            title="Fictional release",
                            text=body,
                            url=urls[ticker],
                            published_at=now - timedelta(seconds=5),
                        ),
                        now - timedelta(seconds=1),
                    )

            # The manifest comes from the separate fictional release inventory, never SQL rows.
            async def certify(end, reviewed):
                outcomes = []
                async with sessions.begin() as session:
                    if settings.discovery_mode == "private":
                        await session.execute(
                            text(
                                "SELECT public.acquire_discovery_theme_lease"
                                "(:epoch, 'private', 'off')"
                            ),
                            {"epoch": settings.discovery_writer_epoch},
                        )
                    for ticker, policy in zip(tickers, policies, strict=True):
                        manifest = Inventory(
                            roster=plan.roster.version,
                            source=policy.source,
                            archive_url=f"https://{policy.host}/independent-archive/",
                            review_ref="fixture-independent-inventory",
                            independent_complete=True,
                            start=START,
                            end=end,
                            reviewed_at=reviewed,
                            editions=(
                                Edition(
                                    provider_key=urls[ticker],
                                    revision=1,
                                    fingerprint=fingerprint(
                                        bodies[ticker], ticker + "-101", "optical", policy.host
                                    ),
                                ),
                            ),
                        )
                        outcomes.append(
                            await session.run_sync(
                                lambda sync, item=manifest: reconcile(
                                    sync.connection(), item, reviewed
                                )
                            )
                        )
                return outcomes

            for ticker in tickers[:2]:
                await release(ticker, bodies[ticker])
            assert (await runtime.capture_cycle(sessions, settings))["admitted"] == 2
            assert await approval_cycle(sessions, settings, respond=respond, clock=lambda: now) == {
                "disabled": 1
            }
            now += timedelta(minutes=1)
            missing = await certify(now, now)
            assert missing[2]["status"] == "gap" and missing[2]["missing"] == 1
            for ticker in tickers[2:]:
                await release(ticker, bodies[ticker])
            assert (await runtime.capture_cycle(sessions, settings))["admitted"] == count - 2
            async with sessions.begin() as session:
                epoch = await session.scalar(
                    text("SELECT public.switch_theme_writer(0, 'discovery')")
                )
            settings.discovery_mode = "private"
            settings.theme_discovery_mode = "off"
            settings.discovery_writer_epoch = epoch
            settings.discovery_approval_launch_json = json.dumps(
                dict(
                    approved=True,
                    roster=plan.roster.version,
                    database="news_agent_alert_tests",
                    monthly_usd="5",
                    pricing=dict(
                        model=OPENAI_DECISION_MODEL,
                        policy="isolated-reviewed-test",
                        reviewed_at=START.isoformat(),
                        expires_at="2099-01-01T00:00:00+00:00",
                        input_per_million="0.1",
                        output_per_million="0",
                        cache_write_per_million="0.025",
                    ),
                )
            )
            assert await approval_cycle(sessions, settings, respond=respond, clock=lambda: now) == {
                "ineligible": 1
            }
            respond.assert_not_called()
            now += timedelta(minutes=1)
            assert all(row["status"] == "matched" for row in await certify(now, now))
            now += timedelta(minutes=1)
            assert await approval_cycle(sessions, settings, respond=respond, clock=lambda: now) == {
                "approved": 1
            }
            respond.assert_awaited_once()
            packet = json.loads(respond.await_args.args[0].body["input"])
            assert len(packet["independent"]) == count and "Wider market" in packet["gaps"][0]
            now += timedelta(minutes=1)
            assert all(row["status"] == "matched" for row in await certify(now, now))
            async with sessions() as session:
                assert await session.scalar(select(db.notices.c.status)) is None
            role = await connection.run_sync(restricted)
            await connection.execute(text("RESET ROLE"))
            cipher = Fernet(Fernet.generate_key())
            calls = []

            async def raw(tool, args):
                calls.append((tool, args))
                async with sessions.begin() as session:
                    await session.execute(text(f"SET LOCAL ROLE {role}"))
                    try:
                        return await session.run_sync(
                            lambda sync: read(
                                sync.connection(), tool, args, cipher=cipher, clock=now
                            )
                        )
                    finally:
                        await session.execute(text("RESET ROLE"))

            app = build_app(raw, ("d" * 40,))
            monkeypatch.setattr(
                httpx2, "AsyncHTTPTransport", lambda **kw: httpx2.ASGITransport(app=app)
            )
            context = SimpleNamespace(
                application=SimpleNamespace(
                    bot_data={
                        "settings": settings,
                        "session_factory": sessions,
                        "chat_graph": SimpleNamespace(
                            main_agent=MainAgent(settings, client=object()), harness=None
                        ),
                    }
                )
            )

            async def submit(prompt, message_id, reply=None):
                message = SimpleNamespace(
                    text=prompt,
                    reply_to_message=reply,
                    reply_text=AsyncMock(return_value=SimpleNamespace(message_id=message_id)),
                )
                await handle_message(
                    SimpleNamespace(
                        effective_user=SimpleNamespace(id=owner),
                        effective_chat=SimpleNamespace(id=owner, type="private"),
                        message=message,
                    ),
                    context,
                )
                message.reply_text.assert_awaited_once()
                return message.reply_text.await_args.args[0]

            async with app.router.lifespan_context(app):
                now += timedelta(minutes=1)
                body = await submit("What changed today?", 41)
                assert "1. " in body and "Ranking through 16:04 UTC" in body, body
                assert [c[0] for c in calls] == ["get_changes", "rank_research"]
                detail = await submit("evidence 1", 42, SimpleNamespace(message_id=41))
                assert calls[-1][1]["mode"] == "exact"
                assert any(url in detail for url in urls.values()), detail
                # A real revision invalidates the existing approval before a new request.
                now += timedelta(minutes=1)
                last = tickers[-1]
                await release(last, bodies[last].replace("received", "withdrew"))
                result = await runtime.capture_cycle(sessions, settings)
                assert result["admitted"] == 1
                now += timedelta(minutes=1)
                corrected = await submit("What changed today?", 43)
                assert "Correction" in corrected and "Corrections only" in corrected, corrected
                assert respond.await_count == 1
                async with sessions() as session:
                    assert await session.scalar(select(db.notices.c.status)) is None
            await transaction.rollback()
    finally:
        await engine.dispose()
