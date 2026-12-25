"""Memory commands through the real graph and a disposable, persistent session."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.app.supervisor import build_supervisor_graph
from news_agent.settings import Settings
from news_agent.storage.models import ConversationEvent, User
from news_agent.storage.repositories import MemoryRepository, ShortTermSessionRepository

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_memory_listing_stays_out_of_persistent_context_after_forget(sessions):  # noqa: F811
    settings = Settings(
        _env_file=None, openai_api_key="", telegram_bot_token="", answer_reflection_enabled=False
    )
    chat = uuid4().int % 10**12
    marker = "Synthetic preference for brief answers"
    async with sessions.begin() as db:
        user = User(telegram_user_id=chat)
        db.add(user)
        await db.flush()
        memory = await MemoryRepository(db).remember(user.id, marker)
        await ShortTermSessionRepository(db).save_state(
            chat,
            {"messages": [{"role": "user", "content": "Earlier question"}]},
            datetime.now(UTC) + timedelta(hours=1),
        )

    async def ask(text: str) -> str:
        result = await graph.ainvoke(
            {"telegram_user_id": chat, "chat_id": chat, "message_text": text}
        )
        return result["final_response"]

    graph = build_supervisor_graph(sessions, settings)
    assert marker in await ask("/memory")
    assert "Memory removed" in await ask(f"/forget {memory.public_id}")
    graph = build_supervisor_graph(sessions, settings)  # Simulate a bot restart.
    replies = [await ask("/memory") for _ in range(8)]
    assert len(set(replies)) == 1
    assert "Earlier question" in replies[0] and marker not in replies[0]
    async with sessions() as db:
        assert not await MemoryRepository(db).list_for_user(user.id)
        assert marker not in str(await ShortTermSessionRepository(db).get_state(chat))
        assert not await db.scalar(
            select(ConversationEvent.id).where(ConversationEvent.user_id == user.id)
        )


async def test_expired_session_is_empty_before_cleanup(sessions):  # noqa: F811
    async with sessions() as db:
        sessions_repo = ShortTermSessionRepository(db)
        chat = uuid4().int % 10**12
        await sessions_repo.save_state(
            chat, {"messages": ["expired"]}, datetime.now(UTC) - timedelta(days=3)
        )
        assert await sessions_repo.get_state(chat) == {}
