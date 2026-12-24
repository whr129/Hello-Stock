from unittest.mock import AsyncMock, MagicMock

import pytest

from news_agent.app.supervisor import SupervisorNodes, build_supervisor_graph
from news_agent.harness import HarnessRequest
from news_agent.harness.service import StockNewsHarness
from news_agent.settings import Settings


@pytest.mark.asyncio
async def test_real_graph_commands_keep_routing_and_owner_at_harness_boundary(monkeypatch):
    settings = Settings(_env_file=None, openai_api_key="", answer_reflection_enabled=False)
    nodes = SupervisorNodes(None, settings)
    nodes.traced = lambda name, func, **kwargs: func
    nodes.load_user_context = AsyncMock(return_value={"user_context": {"user_id": 73}})
    nodes.persist_session = AsyncMock(return_value={})
    nodes.main_agent.run = AsyncMock()
    monkeypatch.setattr("news_agent.app.supervisor.SupervisorNodes", lambda *args: nodes)
    graph = build_supervisor_graph(None, settings)
    session = AsyncMock()
    factory = MagicMock(return_value=session)
    graph.harness.news_agent.session_factory = factory
    graph.harness.runtime_agent.session_factory = factory
    sources = AsyncMock(return_value=[])
    memories = AsyncMock(return_value=[])
    alerts = AsyncMock(return_value=[])
    forget = AsyncMock()
    monkeypatch.setattr("news_agent.storage.repositories.SourceRepository.list_enabled", sources)
    monkeypatch.setattr("news_agent.storage.repositories.MemoryRepository.list_for_user", memories)
    monkeypatch.setattr("news_agent.storage.repositories.MemoryRepository.forget", forget)
    monkeypatch.setattr(
        "news_agent.storage.repositories.RuntimeAlertRepository.list_recent", alerts
    )
    commands = {
        "/skills": ("news_result", "skills", "/forget <memory-id>"),
        "/sources": ("news_result", "source_admin", "No sources enabled yet"),
        "/memory": ("news_result", "memory_admin", "No memory saved yet"),
        "/forget": ("news_result", "memory_admin", "Nothing was deleted."),
        "/alerts": ("runtime_result", "runtime_alerts", "No runtime alerts recorded yet"),
    }
    for command, (key, capability, expected) in commands.items():
        result = await graph.ainvoke(
            {"message_text": command, "telegram_user_id": 81, "chat_id": 81, "runtime_run_id": 91}
        )
        assert expected in result["response"]
        assert result[key]["metadata"]["capability"] == capability
    sources.assert_awaited_once_with(73)
    memories.assert_awaited_once_with(73)
    alerts.assert_awaited_once_with(limit=10)
    forget.assert_not_awaited()
    nodes.main_agent.run.assert_not_awaited()


@pytest.mark.asyncio
async def test_command_adapter_filters_state_and_respects_memory_and_capabilities():
    service = StockNewsHarness(None, Settings(_env_file=None, openai_api_key=""), environ={})
    service.runtime_agent.run = AsyncMock(return_value={"response": "observed"})
    host_state = {
        "route": {"agents": ["runtime"], "capabilities": ["runtime_inspection"]},
        "runtime_run_id": 91,
        "active_step_id": 92,
        "telegram_user_id": 81,
        "chat_id": 81,
        "messages": ["private memory"],
        "unrelated_secret": "do not forward",
        "user_context": {"user_id": 999},
    }
    for profile in ("interactive", "cli"):
        context = service.context(
            principal="owner",
            profile=profile,
            data={
                "supervisor_state": host_state,
                "user_context": {"user_id": 73},
            },
        )
        result = await service.run(
            HarnessRequest(
                operation="command.runtime", profile=profile, arguments={"command": "/runtime"}
            ),
            context,
        )
        assert result.ok
        received = service.runtime_agent.run.await_args.args[0]
        assert received["route"] == host_state["route"]
        assert received["runtime_run_id"] == 91 and received["active_step_id"] == 92
        assert "unrelated_secret" not in received
        if profile == "interactive":
            assert received["user_context"] == {"user_id": 73}
            assert received["messages"] == ["private memory"] and received["chat_id"] == 81
        else:
            assert not received["user_context"] and not received.get("messages")
            assert "chat_id" not in received and "telegram_user_id" not in received
    before = service.runtime_agent.run.await_count
    result = await service.run(
        HarnessRequest(operation="command.runtime", arguments={"command": "/alerts"}),
        service.context(principal="denied", allowed_capabilities=set()),
    )
    assert result.status == "denied" and service.runtime_agent.run.await_count == before
