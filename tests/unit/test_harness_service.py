import asyncio
from types import SimpleNamespace

from news_agent.harness import CapabilitySpec, HarnessRequest, ToolCall
from news_agent.harness.config import ToolConfig
from news_agent.harness.contracts import Contract
from news_agent.harness.runtime import execute_model_batch
from news_agent.harness.service import StockNewsHarness
from news_agent.settings import Settings


class Empty(Contract):
    pass


def harness(**kwargs):
    return StockNewsHarness(None, Settings(_env_file=None, openai_api_key=""), environ={}, **kwargs)


async def test_disabled_tool_blocks_model_guess_and_deterministic_fallback():
    service = harness()
    service.config = service.config.model_copy(
        update={"tools": {"web_search": ToolConfig(enabled=False)}}
    )
    result = await service.run(
        HarnessRequest(operation="chat", arguments={"message_text": "weather"}),
        service.context(principal="alice"),
    )
    assert "not permitted" in result.data["response"]
    async with service.scope(service.context(principal="alice")) as runtime:
        result = await execute_model_batch(
            runtime,
            [ToolCall(id="x", capability_id="stored_articles", arguments={"query": "hidden"})],
            runtime.context,
            {"runtime_agent"},
        )
        assert result[0].status == "denied"


async def test_configured_nested_agent_uses_model_and_shared_budget_without_leaf_deadlock():
    service = harness()
    config = service.config.model_dump()
    config["execution"]["max_parallel_calls"] = 1
    config["models"] = {"custom": {"model": "configured-model"}}
    config["agents"] = {
        "analyst": {"model": "custom", "prompt": "Configured prompt", "tools": ["runtime_agent"]}
    }
    config["profiles"]["cli"]["allowed_capabilities"].append("agent.analyst")
    service.config = type(service.config).model_validate(config)
    calls = []

    class Completions:
        async def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content="research", tool_calls=[]))
                ]
            )

    service.main_agent.client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    context = service.context(principal="cli", profile="cli")
    result = await asyncio.wait_for(
        service.run(
            HarnessRequest(operation="agent.analyst", arguments={"query": "test"}, profile="cli"),
            context,
        ),
        1,
    )
    assert result.ok and result.data == "research"
    assert calls[0]["model"] == "configured-model"
    assert calls[0]["messages"][0]["content"] == "Configured prompt"
    assert len(calls[0]["tools"]) == 1
    assert context.budget.turns == 1


async def test_persisted_trace_has_safe_revisions_status_and_no_arguments(monkeypatch):
    events = []

    class Trace:
        def __init__(self, *args):
            pass

        async def ensure_run(self, **kwargs):
            events.append(("run", kwargs))
            return 10

        async def start_step(self, **kwargs):
            events.append(("step", kwargs))
            return 20

        async def finish_step(self, *args, **kwargs):
            events.append(("finish", kwargs))

        async def finish_run(self, *args, **kwargs):
            events.append(("complete", kwargs))

    monkeypatch.setattr("news_agent.harness.tracing.RuntimeTraceService", Trace)

    async def probe(args, context):
        return "private-result"

    service = StockNewsHarness(
        object(),
        Settings(_env_file=None, openai_api_key=""),
        environ={},
        registrations=[CapabilitySpec(id="probe", input_model=Empty, handler=probe)],
    )
    result = await service.run(
        HarnessRequest(operation="probe"), service.context(principal="private-user")
    )
    assert result.ok
    assert [name for name, _ in events] == ["run", "step", "finish", "complete"]
    metadata = events[1][1]["metadata"]
    assert (
        metadata["status"] == "ok" and metadata["config_revision"] and metadata["registry_revision"]
    )
    assert "private" not in str(events)


async def test_dotenv_model_and_mcp_secret_snapshot_is_private_and_environment_wins(
    tmp_path, monkeypatch
):
    dotenv = tmp_path / ".env"
    dotenv.write_text("TEST_MODEL=dotenv-model\nTEST_MCP_TOKEN=private-fixture-token\n")
    monkeypatch.setenv("TEST_MODEL", "environment-model")
    base = harness()
    config = base.config.model_dump()
    config["models"] = {"custom": {"model_env": "TEST_MODEL"}}
    config["mcp"] = {
        "test": {
            "url": "https://market.example/mcp",
            "auth": {"mode": "bearer_env", "token_env": "TEST_MCP_TOKEN"},
        }
    }
    seen = []

    class Adapter:
        def __init__(self, name, config, *, principal, oauth, environ):
            seen.append(environ[config.auth.token_env])
            self.diagnostics = {"status": "ready", "tools": {}}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def capabilities(self):
            return []

    monkeypatch.setattr("news_agent.harness.service.MCPAdapter", Adapter)
    service = StockNewsHarness(
        None,
        Settings(_env_file=None, openai_api_key=""),
        config=type(base.config).model_validate(config),
        env_file=dotenv,
    )
    assert service.config.models["custom"].resolve_model(service.environ) == "environment-model"
    result = await service.run(
        HarnessRequest(operation="inspect"), service.context(principal="test")
    )
    assert seen == ["private-fixture-token"]
    assert "private-fixture-token" not in result.model_dump_json()
