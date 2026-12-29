"""Real private reads and reservations, fictional issuers and a recorded provider."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import test_discovery_proposals_postgres as fixtures
from cryptography.fernet import Fernet
from sqlalchemy import select, update
from test_alert_storage_postgres import URL
from test_discovery_proposals_postgres import PRODUCT
from test_discovery_reader_postgres import cover_through
from test_discovery_walkthrough_postgres import VOTE, day

from news_agent.agent.main_agent import MainAgent
from news_agent.bot import research_chat as chat
from news_agent.bot.research_replies import remember_report, resolve_reply
from news_agent.discovery import models as db
from news_agent.discovery.publication import prepare, replay_vote, revoke
from news_agent.discovery.reads import read
from news_agent.settings import Settings

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
sessions = fixtures.sessions
NOW = day(10) + timedelta(hours=1)


def populate(conn):
    packet = prepare(conn, PRODUCT, PRODUCT + " commercial milestones", day(10))
    assert replay_vote(conn, packet, VOTE, day(10)) == "approved"
    cover_through(conn, NOW)


@pytest.fixture
async def app(sessions, monkeypatch):
    async with sessions.begin() as session:
        await (await session.connection()).run_sync(populate)
    cipher = Fernet(Fernet.generate_key())

    async def lookup(settings, tool, args):
        async with sessions.begin() as session:
            return await (await session.connection()).run_sync(
                read, tool, args, cipher=cipher, clock=NOW
            )

    monkeypatch.setattr(chat, "read_discovery", lookup)
    stamp = datetime.now(UTC)
    launch = dict(
        approved=True,
        roster="unseeded",
        database="news_agent_alert_tests",
        monthly_usd="5",
        validated_skills=["daily-research", "weekly-review"],
        pricing=dict(
            model="fictional-model",
            policy="isolated-test-v1",
            reviewed_at=(stamp - timedelta(days=1)).isoformat(),
            expires_at=(stamp + timedelta(days=1)).isoformat(),
            input_per_million="1",
            output_per_million="2",
            cache_write_per_million="0",
        ),
    )
    settings = Settings(
        _env_file=None,
        discovery_mode="private",
        change_capture_enabled=True,
        issuer_feeds_enabled=True,
        discovery_capture_roster="unseeded",
        discovery_writer_epoch=1,
        main_agent_model="fictional-model",
        openai_api_key="fictional",
        discovery_ranking_launch_json=json.dumps(launch),
    )
    data = {
        "settings": settings,
        "session_factory": sessions,
        "chat_graph": SimpleNamespace(
            main_agent=MainAgent(settings, client=object()), harness=None
        ),
    }

    async def ask(text="What changed today?", reply=None):
        message = SimpleNamespace(text=text, reply_to_message=reply)
        return await chat._prepare(data, 7, message, NOW)

    # Every branch, including the negative tests, is isolated from provider I/O.
    transport = AsyncMock()
    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(transport), **kw)
    )
    return ask, transport, settings


def answer(positions, omission, reason="exposure"):
    value = dict(positions=positions, reason=reason, omission=omission)
    return httpx.Response(
        200,
        json={
            "model": "fictional-model",
            "status": "completed",
            "usage": {"input_tokens": 200, "output_tokens": 40},
            "output": [
                {"type": "reasoning"},
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": json.dumps(value)}],
                },
            ],
        },
    )


async def test_telegram_reorder_exact_reply_and_shared_reservation(app, sessions):
    ask, transport, settings = app
    config = settings.discovery_ranking_launch_json
    settings.discovery_ranking_launch_json = ""
    _, baseline = await ask()
    assert baseline.policy == "B" and len(baseline.shortlist) == 3
    transport.assert_not_called()
    settings.discovery_ranking_launch_json = config
    transport.return_value = answer([3, 1], 2)
    request, result = await ask()
    assert result.policy == "C", result
    assert result.shortlist == baseline.shortlist
    assert [r["id"] for r in result.items] == [baseline.shortlist[2], baseline.shortlist[0]]
    assert len(result.calls) == 4 and len({c["pin"] for c in result.calls}) == 1
    wire = transport.await_args.args[0]
    assert str(wire.url) == "https://api.openai.com/v1/responses"
    body = json.loads(wire.content)
    assert not body["store"] and body["text"]["format"]["strict"] and "tools" not in body
    packet = json.loads(body["input"])
    assert packet["skill"] == "daily-research" and packet["limit"] == 2
    assert len(packet["candidates"]) == 3 and packet["candidates"][0]["signals"]["role"]
    assert all("refs" not in row and "id" not in row for row in packet["candidates"])
    assert all(
        secret not in wire.content.decode() for secret in [result.calls[0]["pin"], "fixture-only"]
    )
    body, page = next(chat._pages(request, result))
    assert "exposure" in body and result.items[0]["title"] in body
    await remember_report(sessions, 7, 42, request, page)
    exact = await resolve_reply(sessions, 7, 42, "evidence 1", NOW)
    assert list(exact.references) == result.items[0]["refs"]
    _, reply = await ask("evidence 1", SimpleNamespace(message_id=42))
    assert reply.items[0]["refs"] == result.items[0]["refs"]
    _, repeat = await ask()
    assert repeat.policy == "B" and repeat.fallback == "duplicate"
    assert "original ranking (B)" in next(chat._pages(request, repeat))[0]
    assert transport.await_count == 1
    async with sessions.begin() as session:
        reservation = (await session.execute(select(db.reservations))).one()
        assert reservation.purpose == "ranking_c" and reservation.status == "settled"
        assert reservation.actual > 0
        assert await session.scalar(select(db.notices.c.status)) is None


async def test_weekly_abstention_preserves_the_report_boundary(app):
    ask, transport, _ = app
    transport.return_value = answer([], 1, "uncertainty")
    req, result = await ask("/weekly")
    assert result.policy == "C" and not result.items and result.omission
    assert "selected no items" in next(chat._pages(req, result))[0]
    packet = json.loads(json.loads(transport.await_args.args[0].content)["input"])
    assert packet["limit"] == 5
    evidence = packet["candidates"][0]["signals"]["support"]
    assert len(evidence) == 3 and all(PRODUCT in fact["excerpt"] for fact in evidence)
    assert [call["tool"] for call in result.calls] == [
        "get_changes",
        "rank_research",
        "search_evidence",
        "get_changes",
        "rank_research",
    ]
    assert len({call["pin"] for call in result.calls}) == 1


@pytest.mark.parametrize("failure", ["no_model_right", "no_budget", "disabled_skill", "expiry"])
async def test_no_provider_on_unauthorized_selection(app, sessions, failure):
    ask, transport, settings = app
    launch = json.loads(settings.discovery_ranking_launch_json)
    if failure == "no_model_right":
        async with sessions.begin() as session:
            await session.execute(
                update(db.policies)
                .where(db.policies.c.issuer == "C")
                .values(uses=["fetch", "store", "index", "quote"])
            )
    if failure == "no_budget":
        launch["monthly_usd"] = "0.00001"
    if failure == "disabled_skill":
        launch["validated_skills"] = ["weekly-review"]
    if failure == "expiry":
        launch["pricing"]["expires_at"] = launch["pricing"]["reviewed_at"]
    settings.discovery_ranking_launch_json = json.dumps(launch)
    _, result = await ask()
    assert result.policy == "B" and len(result.items) == 2
    assert (
        result.fallback
        == {
            "no_model_right": "denied",
            "no_budget": "limit",
            "disabled_skill": None,
            "expiry": "invalid_pricing",
        }[failure]
    )
    transport.assert_not_called()
    async with sessions.begin() as session:
        assert await session.scalar(select(db.reservations.c.status)) is None


@pytest.mark.parametrize("outage", [False, True])
async def test_revocation_in_flight_withholds_b_and_c(app, sessions, outage):
    ask, transport, _ = app

    async def withdraw(request):
        async with sessions.begin() as session:
            await (await session.connection()).run_sync(revoke, "A", day(11))
        if outage:
            raise TimeoutError
        return answer([2], 1)

    transport.side_effect = withdraw
    _, result = await ask()
    transport.assert_awaited_once()
    assert result.status == "partial" and not result.items
    assert not result.shortlist and "SIMB" not in result.text


async def test_model_permission_lost_mid_call_discards_choice_but_preserves_display(app, sessions):
    ask, transport, _ = app

    async def remove_model_right(request):
        async with sessions.begin() as session:
            await session.execute(
                update(db.policies)
                .where(db.policies.c.issuer == "A")
                .values(uses=["fetch", "store", "index", "quote"])
            )
        return answer([3], 1)

    transport.side_effect = remove_model_right
    _, result = await ask()
    assert result.fallback == "stale" and result.policy == "B"
    assert tuple(row["id"] for row in result.items) == result.shortlist[:2]
    transport.assert_awaited_once()
