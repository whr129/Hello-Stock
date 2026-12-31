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
