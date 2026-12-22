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
