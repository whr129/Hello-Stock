from unittest.mock import AsyncMock

import pytest

from news_agent.agent.reflection import ReflectionDecision
from news_agent.app.supervisor import SupervisorNodes, build_supervisor_graph
from news_agent.settings import Settings


@pytest.fixture
def supervisor(monkeypatch):
    settings = Settings(
        openai_api_key="", answer_reflection_enabled=True, answer_reflection_max_retries=1
    )
    nodes = SupervisorNodes(None, settings)
    nodes.traced = lambda name, func, **kwargs: func
    nodes.load_user_context = AsyncMock(return_value={})
    nodes.persist_session = AsyncMock(return_value={})
    nodes.main_agent.run = AsyncMock(return_value=("main response", []))
    nodes._run_domain = AsyncMock(side_effect=lambda name, agent, state: {"response": name})
    nodes.reflection_service.reflect = AsyncMock(return_value=ReflectionDecision("pass", "ok"))
    monkeypatch.setattr("news_agent.app.supervisor.SupervisorNodes", lambda *args: nodes)
    return build_supervisor_graph(None, settings), nodes


@pytest.mark.parametrize(
    ("message", "expected", "capability"),
    [
        ("/removesource 3", "news", "source_admin"),
        ("/runtime", "runtime", "runtime_inspection"),
        ("/research AAPL tsla", "research", "market_research"),
        ("What happened in the last refresh?", "main response", "runtime_inspection"),
        ("/brief", "main response", None),
    ],
)
async def test_supervisor_dispatches_and_persists(supervisor, message, expected, capability):
    graph, nodes = supervisor
    result = await graph.ainvoke({"message_text": message})

    assert result["route"]["capabilities"] == ([capability] if capability else [])
    assert result["args"] == (message.split()[1:] if message.startswith("/") else [])
    nodes.load_user_context.assert_awaited_once()
    nodes.reflection_service.reflect.assert_awaited_once()
    assert result["response"].splitlines()[0] == expected
    assert nodes.main_agent.run.await_count + nodes._run_domain.await_count == 1
    nodes.persist_session.assert_awaited_once()
    assert nodes.persist_session.await_args.args[0]["response"] == result["response"]


@pytest.mark.parametrize("second_verdict", ["pass", "retry"])
async def test_supervisor_retries_with_corrected_agent_only_once(supervisor, second_verdict):
    graph, nodes = supervisor
    nodes.reflection_service.reflect.side_effect = [
        ReflectionDecision("retry", "missing evidence", corrected_agent="research"),
        ReflectionDecision(second_verdict, "reviewed"),
    ]

    result = await graph.ainvoke({"message_text": "what is NVDA doing?"})

    assert result["route"]["capabilities"] == ["general_search"]
    nodes.main_agent.run.assert_awaited_once()
    nodes._run_domain.assert_awaited_once()
    assert result["response"].startswith("research")
    assert result["reflection_attempts"] == 1
    assert result["reflection_exhausted"] is (second_verdict == "retry")
    nodes.persist_session.assert_awaited_once()
    saved = nodes.persist_session.await_args.args[0]["response"]
    assert ("could not confidently repair" in saved) is (second_verdict == "retry")


@pytest.mark.parametrize("message", ["NVDA", "/research NVDA"])
async def test_private_owner_graph_cannot_dispatch_legacy_research(supervisor, message):
    graph, nodes = supervisor
    for settings in (nodes.settings, graph.harness.settings):
        settings.telegram_owner_user_id = 7
        settings.telegram_research_token = "configured"
    nodes.reflection_service.reflect.return_value = ReflectionDecision(
        "retry", "missing evidence", corrected_agent="research"
    )
    result = await graph.ainvoke({"message_text": message, "telegram_user_id": 7, "chat_id": 7})
    nodes._run_domain.assert_not_awaited()
    assert "reflection retry" not in result["response"]
    assert "/company" in result["response"]


async def test_private_owner_graph_limits_model_and_fallback_capabilities(supervisor):
    from news_agent.harness.runtime import current_runtime

    graph, nodes = supervisor
    graph.harness.settings.telegram_owner_user_id = 7
    graph.harness.settings.telegram_research_token = "configured"

    async def inspect(**kwargs):
        runtime = current_runtime()
        assert runtime.context.data["private_research_chat"] is True
        assert "research_agent" not in runtime.context.allowed_capabilities
        assert "command.research" not in runtime.context.allowed_capabilities
        assert {"web_search", "memory_search", "news_admin", "runtime_agent"}.issubset(
            runtime.context.allowed_capabilities
        )
        return "general response", []

    nodes.main_agent.run.side_effect = inspect
    result = await graph.ainvoke({"message_text": "hello", "telegram_user_id": 7, "chat_id": 7})
    assert result["response"] == "general response"


@pytest.mark.parametrize("model_available", [False, True])
async def test_private_graph_real_agent_never_executes_legacy_tool(supervisor, model_available):
    from types import SimpleNamespace

    from news_agent.agent.main_agent import MainAgent

    graph, nodes = supervisor
    settings = graph.harness.settings
    settings.telegram_owner_user_id = 7
    settings.telegram_research_token = "configured"
    agent = MainAgent(settings)
    nodes.main_agent.run = agent.run
    if model_available:
        call = SimpleNamespace(
            id="legacy",
            function=SimpleNamespace(name="research_agent", arguments='{"query":"NVDA"}'),
        )
        completion = AsyncMock(
            side_effect=[
                SimpleNamespace(
                    choices=[
                        SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=[call]))
                    ]
                ),
                RuntimeError("model unavailable"),
            ]
        )
        agent.client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=completion))
        )
    else:
        agent.client = None
    result = await graph.ainvoke(
        {
            "message_text": "NVDA",
            "telegram_user_id": 7,
            "chat_id": 7,
        }
    )
    nodes._run_domain.assert_not_awaited()
    assert "Market research candidates" not in result["response"]
    assert "Tool 'research_agent'" not in result["response"]
    assert "/evidence" in result["response"]
    if model_available:
        exposed = completion.call_args_list[0].kwargs["tools"]
        assert "research_agent" not in {tool["function"]["name"] for tool in exposed}
        calls = result["metadata"]["main_agent_tool_calls"]
        assert calls[0]["ok"] is False


@pytest.mark.parametrize(
    ("message", "response"), [("/runtime", "runtime"), ("/removesource 3", "news")]
)
async def test_private_graph_preserves_admin_dispatch(supervisor, message, response):
    graph, nodes = supervisor
    for settings in (nodes.settings, graph.harness.settings):
        settings.telegram_owner_user_id = 7
        settings.telegram_research_token = "configured"
    result = await graph.ainvoke({"message_text": message, "telegram_user_id": 7, "chat_id": 7})
    assert result["response"] == response
    nodes._run_domain.assert_awaited_once()
