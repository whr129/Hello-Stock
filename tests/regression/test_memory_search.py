from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.agent import tools as tool_module
from news_agent.settings import Settings
from news_agent.storage.repositories import MemoryRepository


@pytest.mark.asyncio
async def test_main_agent_memory_search_tool(monkeypatch) -> None:
    seen = {}

    class FakeEmbeddingService:
        def __init__(self, settings):
            del settings

        async def embed_text(self, query):
            seen["query"] = query
            return [0.0]

    async def search(self, **kwargs):
        seen.update(kwargs)
        return [SimpleNamespace(memory_text="remembered fact")]

    monkeypatch.setattr(MemoryRepository, "semantic_search_for_user", search)

    monkeypatch.setattr(tool_module, "EmbeddingService", FakeEmbeddingService)
    built = tool_module.build_main_tools(
        AsyncMock,
        Settings(openai_api_key=""),
        research_agent=object(),
        runtime_agent=object(),
    )
    result = await built["memory_search"].execute("query", user_id=7)
    assert result == "Relevant stored memory:\n- remembered fact"
    assert seen["query"] == "query"
    assert seen["user_id"] == 7
