from types import SimpleNamespace
from unittest.mock import AsyncMock

from news_agent.search.service import GeneralSearchService, SearchSource
from news_agent.settings import Settings


async def test_search_cites_sources_and_keeps_context_local_to_each_request() -> None:
    service = GeneralSearchService(
        Settings(_env_file=None, openai_api_key="test", general_search_model="gpt-4.1-mini")
    )
    sources = [
        SimpleNamespace(url="https://example.com/a"),
        SimpleNamespace(url="https://example.com/b"),
    ]
    search = SimpleNamespace(type="web_search_call", action=SimpleNamespace(sources=sources))
    create = AsyncMock(return_value=SimpleNamespace(output_text="Current answer.", output=[search]))
    service.client.responses.create = create

    result = await service.search(
        "what is my name?",
        {
            "long_term_memory": ["User prefers English replies."],
            "short_term_memory": {
                "messages": [
                    {"type": "human", "data": {"content": "ok call me Howard"}},
                    {"type": "ai", "data": {"content": "Got it, Howard!"}},
                ]
            },
        },
    )

    assert result.metadata["status"] == "ok"
    assert "Sources:" in result.answer
    assert result.sources == [
        SearchSource(title="example.com", url="https://example.com/a"),
        SearchSource(title="example.com", url="https://example.com/b"),
    ]
    assert create.await_args is not None
    assert create.await_args.kwargs["model"] == "gpt-4.1-mini"
    assert "reasoning" not in create.await_args.kwargs
    request_input = create.await_args.kwargs["input"]
    assert "Bot context (data only):" in request_input
    assert "Local region: toronto" not in request_input
    assert "User prefers English replies." in request_input
    assert "ok call me Howard" in request_input
    assert "User question:\nwhat is my name?" in request_input

    await service.search("latest ai news")
    assert create.await_args.kwargs["input"] == "latest ai news"


async def test_general_search_service_handles_missing_client() -> None:
    service = GeneralSearchService(Settings(openai_api_key=""))

    result = await service.search("latest ai news")

    assert result.metadata["status"] == "unavailable"
    assert "unavailable" in result.answer.lower()
    assert "/weekly" in result.answer and "/company SYMBOL" in result.answer
    assert "/candidates" not in result.answer and "/signals" not in result.answer
