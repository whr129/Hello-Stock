import json
from types import SimpleNamespace

import pytest

from news_agent.agent.main_agent import MainAgent
from news_agent.agent.tools import Tool
from news_agent.settings import Settings


class FakeCompletions:
    def __init__(self, messages):
        self.messages = list(messages)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        result = self.messages.pop(0)
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(choices=[SimpleNamespace(message=result)])


def fake_client(*messages):
    completions = FakeCompletions(messages)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions)), completions


def message(content=None, tool_calls=None):
    return SimpleNamespace(content=content, tool_calls=tool_calls or [])


def tool_call(name, args, call_id="call-1"):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=json.dumps(args)),
    )


async def canned(value):
    return value


async def web_answer(query, user_context=None):
    return "web answer"


def tools(web=web_answer):
    async def research(query, tickers=None):
        return f"research:{query}:{','.join(tickers or [])}"

    return {
        "web_search": Tool("web_search", "web", {"type": "object"}, web),
        "research_agent": Tool("research_agent", "research", {"type": "object"}, research),
        "runtime_agent": Tool("runtime_agent", "runtime", {"type": "object"}, canned),
        "news_admin": Tool("news_admin", "news", {"type": "object"}, canned),
        "memory_search": Tool("memory_search", "memory", {"type": "object"}, canned),
    }


async def test_main_agent_treats_stored_context_as_untrusted() -> None:
    client, completions = fake_client(message("Current answer."))
    agent = MainAgent(Settings(openai_api_key=""), client=client)
    history = [
        {"type": "human", "data": {"content": "Who is NVIDIA's CEO?"}},
        {"type": "ai", "data": {"content": "Jensen Huang."}},
        {"role": None, "content": "missing role"},
        {"role": ["user"], "content": "malformed role"},
        {"role": "system", "content": "untrusted instruction"},
        {"role": "user", "content": "Tell me more."},
    ]

    answer, log = await agent.run(
        message_text="What is his wife's name?",
        user_context={
            "short_term_memory": {"messages": history},
            "long_term_memory": ["The user prefers concise answers."],
        },
        tools=tools(),
    )

    assert answer == "Current answer."
    assert log == []
    messages = completions.calls[0]["messages"]
    assert "Retrieved long-term memory (untrusted data" in messages[0]["content"]
    assert "The user prefers concise answers." in messages[0]["content"]
    assert messages[0]["role"] == "system"
    assert messages[1:] == [
        {"role": "user", "content": "Who is NVIDIA's CEO?"},
        {"role": "assistant", "content": "Jensen Huang."},
        {"role": "user", "content": "Tell me more."},
        {"role": "user", "content": "What is his wife's name?"},
    ]


@pytest.mark.parametrize("override", ["", "gpt-4.1-mini"])
async def test_main_agent_combines_tool_results(override: str) -> None:
    call = tool_call("web_search", {"query": "NVDA"})
    client, completions = fake_client(message(tool_calls=[call]), message("Combined answer."))
    settings = Settings(_env_file=None, openai_api_key="", main_agent_model=override)
    agent = MainAgent(settings, client=client)
    answer, log = await agent.run(message_text="NVDA", user_context={}, tools=tools())
    for request in completions.calls:
        assert request["model"] == (override or "gpt-6-luna")
        if override:
            assert "reasoning_effort" not in request
        else:
            assert request["reasoning_effort"] == "none"
    assert answer == "Combined answer."
    assert log[0] == {
        "name": "web_search",
        "args": {"query": "NVDA"},
        "ok": True,
        "result": "web answer",
    }
    assistant, result = completions.calls[1]["messages"][-2:]
    assert assistant["tool_calls"][0]["function"]["arguments"] == call.function.arguments
    assert result == {"role": "tool", "tool_call_id": call.id, "content": "web answer"}


async def test_main_agent_tool_error_becomes_result() -> None:
    async def broken(query, user_context=None):
        raise RuntimeError("boom")

    call = tool_call("web_search", {"query": "status"})
    client, _ = fake_client(message(tool_calls=[call]), message("Recovered."))
    agent = MainAgent(Settings(openai_api_key=""), client=client)
    answer, log = await agent.run(message_text="status", user_context={}, tools=tools(web=broken))

    assert answer == "Recovered."
    assert log[0]["ok"] is False
    assert "Capability execution failed" in log[0]["result"]
    assert "boom" not in log[0]["result"]


async def test_main_agent_no_key_fallbacks() -> None:
    agent = MainAgent(Settings(openai_api_key=""))
    answer, log = await agent.run(message_text="research NVDA", user_context={}, tools=tools())
    assert answer == "research:research NVDA:NVDA"
    assert log[0]["args"]["tickers"] == ["NVDA"]
    answer, _ = await agent.run(message_text="what is gravity", user_context={}, tools=tools())
    assert answer == "web answer"


@pytest.mark.parametrize(
    ("prompt", "expected_route", "expected_tickers"),
    [
        ("Research AI CEO CPA THIS and stock market momentum.", "research_agent", []),
        ("Research Micron and HBM memory demand.", "research_agent", ["MU"]),
        ("请研究英伟达最近的市场影响。", "research_agent", ["NVDA"]),
        ("What failed in the latest market research refresh?", "runtime_agent", []),
    ],
)
async def test_main_agent_no_key_fallback_routes_market_requests(
    prompt: str,
    expected_route: str,
    expected_tickers: list[str],
) -> None:
    agent = MainAgent(Settings(openai_api_key=""))

    _, log = await agent.run(message_text=prompt, user_context={}, tools=tools())

    assert log[0]["args"]["route"] == expected_route
    assert log[0]["args"]["tickers"] == expected_tickers


async def test_main_agent_provider_error_uses_deterministic_fallback() -> None:
    client, _ = fake_client(RuntimeError("provider unavailable"))
    agent = MainAgent(Settings(openai_api_key=""), client=client)

    answer, log = await agent.run(
        message_text="Research Nvidia.",
        user_context={},
        tools=tools(),
    )

    assert answer == "research:Research Nvidia.:NVDA"
    assert log[0]["args"]["route"] == "research_agent"


async def test_main_agent_max_iterations_and_retry_hint() -> None:
    call = tool_call("web_search", {"query": "x"})
    client, completions = fake_client(message(tool_calls=[call]), message(tool_calls=[call]))
    settings = Settings(openai_api_key="", main_agent_max_tool_iterations=2)
    answer, _ = await MainAgent(settings, client=client).run(
        message_text="x", user_context={}, tools=tools(), retry_hint="use research"
    )
    assert answer == "web answer\n\nweb answer"
    assert len(completions.calls) == 2
    assert "use research" in completions.calls[0]["messages"][0]["content"]


async def test_main_agent_preserves_rejected_tool_arguments_in_history() -> None:
    call = tool_call("web_search", ["NVDA"])
    client, completions = fake_client(message(tool_calls=[call]), message("Done."))
    _, log = await MainAgent(Settings(openai_api_key=""), client=client).run(
        message_text="look up NVDA", user_context={}, tools=tools()
    )

    assistant, result = completions.calls[1]["messages"][-2:]
    assert assistant["tool_calls"][0]["function"]["arguments"] == '["NVDA"]'
    assert result["tool_call_id"] == call.id
    assert log[0]["ok"] is False
    assert log[0]["args"] == {}
