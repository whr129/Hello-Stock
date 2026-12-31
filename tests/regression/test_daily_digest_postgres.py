"""Synthetic RSS revisions through real PostgreSQL, Telegram dispatch and saved replies."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import delete
from telegram import Update
from telegram.ext import Application
from telegram.request import BaseRequest
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.bot import research_chat
from news_agent.bot.handlers import register_handlers
from news_agent.digest import daily_digest
from news_agent.settings import Settings
from news_agent.storage.models import RuntimeRun, Source
from news_agent.v2.capture import capture_item
from news_agent.v2.models import MarketObservation

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")
NOW = datetime(2026, 3, 20, 18, tzinfo=UTC)
BOT = {"id": 501, "first_name": "Fixture", "is_bot": True, "username": "fixture_bot"}


class TelegramRecorder(BaseRequest):
    """Capture only Bot API acknowledgements. No Telegram credentials or network."""

    read_timeout = 5

    def __init__(self):
        self.replies = []

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **kwargs):
        if url.endswith("/getMe"):
            result = BOT
        else:
            assert url.endswith("/sendMessage")
            params = request_data.parameters
            result = {
                "message_id": len(self.replies) + 100,
                "from": BOT,
                "date": int(NOW.timestamp()),
                "chat": {"id": int(params["chat_id"]), "type": "private"},
                "text": params["text"],
            }
            self.replies.append(result)
        return 200, json.dumps({"ok": True, "result": result}).encode()


async def test_private_digest_to_receipt_and_withdrawal(sessions, monkeypatch):  # noqa: F811
    owner = uuid4().int % 1_000_000_000 + 1
    recorder = TelegramRecorder()
    app = (
        Application.builder()
        .token("501:offline")
        .request(recorder)
        .get_updates_request(recorder)
        .updater(None)
        .build()
    )
    app.bot_data.update(
        settings=Settings(
            _env_file=None,
            telegram_owner_user_id=owner,
            openai_api_key="",
            telegram_research_token="",
            v2_telegram_enabled=False,
            change_capture_enabled=True,
            v2_reports_enabled=True,
        ),
        session_factory=sessions,
    )
    register_handlers(app)
    monkeypatch.setattr(research_chat, "datetime", SimpleNamespace(now=lambda tz: NOW))

    async def send(text, reply=None, user=owner, kind="private"):
        n = len(recorder.replies)
        message = {
            "message_id": n + 1,
            "date": int(NOW.timestamp()),
            "text": text,
            "from": {"id": user, "is_bot": False, "first_name": "Fixture"},
            "chat": {"id": user, "type": kind},
        }
        if text.startswith("/"):
            message["entities"] = [
                {"type": "bot_command", "offset": 0, "length": len(text.split()[0])}
            ]
        if reply:
            message["reply_to_message"] = reply
        await app.process_update(Update.de_json({"update_id": n + 1, "message": message}, app.bot))
        return [r["text"] for r in recorder.replies[n:]]

    sources = []

    async def store(session, source, title, minutes, **metadata):
        return await capture_item(
            session,
            source,
            url=source.url + "/story",
            title=title,
            text=f"Release about {title}",
            published_at=NOW - timedelta(minutes=minutes + 5),
            observed_at=NOW - timedelta(minutes=minutes),
            eligible=False,
            metadata=metadata,
        )

    try:
        async with sessions.begin() as session:
            for i, title in enumerate(
                (
                    "Bay connects battery storage to island grid",
                    "Port approves battery storage lease",
                    "Hill delayed battery storage project until October",
                    "Unpublished future headline",
                    "Expired story",
                    "Disabled source",
                ),
                1,
            ):
                url = f"https://source{i}.example/{owner}"
                source = Source(
                    name="Demo", url=url, external_account=url, config={"discovery_enabled": True}
                )
                session.add(source)
                await session.flush()
                sources.append(source)
                row = await store(session, source, title, {4: -120, 5: 1500}.get(i, i * 10))
                if i < 3:
                    row.embedding = [1.0] * 1536
                    row.embedding_model = "synthetic"
                    row.metadata_json = {**row.metadata_json, "embedding_at": NOW.isoformat()}
                if i == 6:
                    source.enabled = False
        _, scoped = await daily_digest(sessions, NOW, feeds=(sources[0].url,))
        assert len(scoped.items) == 1 and "No clear shared topic" in scoped.selection_note
        async with app:
            assert not await send("/digest", user=owner + 1)
            assert not await send("/digest", kind="group")
            [help_text] = await send("/start")
            assert "/digest" in help_text and "/themes" not in help_text
            [body] = await send("/digest")
            assert "battery storage in three headlines" in body and "Exploratory" in body
            assert "3 story groups" in body and body.count("https://") == 3
            assert "firm date?" in body and "evidence 1" in body
            sent = recorder.replies[-1]
            assert await send("/research") == [body]
            [exact] = await send("evidence 1", sent)
            assert sources[0].url in exact and sources[1].url not in exact
            assert await send("evidence 1?", sent) == [exact]
            [search] = await send("/evidence battery storage")
            assert sources[1].url in search
            async with sessions.begin() as session:
                await store(session, sources[0], "Withdrawn", 1, withdrawn=True)
            [removed] = await send("evidence 1", sent)
            assert "No replacement" in removed and "https://" not in removed
            [sparse] = await send("/digest")
            assert "No clear shared topic" in sparse and sources[0].url not in sparse
    finally:
        ids = [s.id for s in sources]
        async with sessions.begin() as session:
            await session.execute(delete(RuntimeRun).where(RuntimeRun.telegram_user_id == owner))
            await session.execute(
                delete(MarketObservation).where(MarketObservation.source_id.in_(ids))
            )
            await session.execute(delete(Source).where(Source.id.in_(ids)))
