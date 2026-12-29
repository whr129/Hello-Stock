import io
from unittest.mock import AsyncMock, Mock

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.exc import ArgumentError
from starlette.testclient import TestClient
from test_discovery_reports import END, START, read

from news_agent.discovery import mcp_server, preview
from news_agent.discovery.reports import ReportRequest
from news_agent.v2 import mcp_server as legacy

OLD = "v" * 40
NEW = "d" * 40


@pytest.fixture
def runtime(monkeypatch):
    for name in (
        "DISCOVERY_MODE", "DISCOVERY_MCP_ENABLED", "DISCOVERY_MCP_DATABASE_URL",
        "DISCOVERY_MCP_TOKEN", "DISCOVERY_MCP_CODEX_TOKEN", "DISCOVERY_MCP_PIN_KEY",
        "V2_MCP_CODEX_TOKEN", "DATABASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("V2_MCP_TOKEN", OLD)
    monkeypatch.setenv("V2_MCP_DATABASE_URL", "postgresql+asyncpg://old@localhost/fixture")
    factory = Mock()
    monkeypatch.setattr(legacy, "read_session_factory", Mock(return_value=factory))
    server = Mock()
    monkeypatch.setattr(legacy.uvicorn, "run", server)
    return server


def list_tools(client, path, token):
    return client.post(
        path,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json, text/event-stream",
        },
    )


def test_default_entrypoint_exposes_only_legacy(runtime):
    legacy.main()
    app = runtime.call_args.args[0]
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert len(list_tools(client, "/mcp", OLD).json()["result"]["tools"]) == 5
        assert list_tools(client, "/discovery/mcp", OLD).status_code == 404


def test_opt_in_entrypoint_keeps_separate_catalog_credentials(runtime, monkeypatch):
    monkeypatch.setenv("DISCOVERY_MODE", "private")
    monkeypatch.setenv("DISCOVERY_MCP_ENABLED", "1")
    monkeypatch.setenv("DISCOVERY_MCP_TOKEN", NEW)
    engine = Mock(dispose=AsyncMock())
    monkeypatch.setattr(mcp_server, "configured_database", lambda: (engine, AsyncMock()))
    legacy.main()
    with TestClient(runtime.call_args.args[0], base_url="http://127.0.0.1:8000") as client:
        assert len(list_tools(client, "/mcp", OLD).json()["result"]["tools"]) == 5
        assert len(list_tools(client, "/discovery/mcp", NEW).json()["result"]["tools"]) == 7
        assert list_tools(client, "/discovery/mcp", OLD).status_code == 401
        assert list_tools(client, "/mcp", NEW).status_code == 401
    engine.dispose.assert_awaited_once()


@pytest.mark.parametrize("mode,token", [("shadow", NEW), ("private", OLD), ("private", "")])
def test_bad_opt_in_configuration_never_starts_listener(runtime, monkeypatch, mode, token):
    monkeypatch.setenv("DISCOVERY_MODE", mode)
    monkeypatch.setenv("DISCOVERY_MCP_ENABLED", "1")
    monkeypatch.setenv("DISCOVERY_MCP_TOKEN", token)
    with pytest.raises(SystemExit, match="Invalid discovery MCP configuration"):
        legacy.main()
    runtime.assert_not_called()


def test_discovery_connection_never_reuses_legacy_or_application_credentials(
    runtime, monkeypatch,
):
    monkeypatch.setenv("DISCOVERY_MODE", "shadow")
    monkeypatch.setenv("DISCOVERY_MCP_PIN_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://application@localhost/fixture")
    for target in (
        "postgresql+asyncpg://old@localhost/fixture",
        "postgresql+asyncpg://application@localhost/fixture",
    ):
        monkeypatch.setenv("DISCOVERY_MCP_DATABASE_URL", target)
        with pytest.raises(ValueError, match="separate restricted reader"):
            mcp_server.configured_database()


def test_bad_database_configuration_is_redacted_before_start(runtime, monkeypatch):
    monkeypatch.setenv("DISCOVERY_MODE", "private")
    monkeypatch.setenv("DISCOVERY_MCP_ENABLED", "1")
    monkeypatch.setenv("DISCOVERY_MCP_TOKEN", NEW)
    monkeypatch.setattr(
        mcp_server, "configured_database", Mock(side_effect=ArgumentError("PRIVATE_DSN"))
    )
    with pytest.raises(SystemExit, match="^Invalid discovery MCP configuration$"):
        legacy.main()
    runtime.assert_not_called()


async def test_operator_preview_uses_mcp_validation_and_pinned_skill(monkeypatch):
    engine = Mock(dispose=AsyncMock())
    observed = AsyncMock(side_effect=read)
    monkeypatch.setattr(preview, "configured_database", lambda: (engine, observed))
    result = await preview.preview(
        ReportRequest(skill="daily-research", start=START, end=END, trigger="preview")
    )
    assert result["status"] == "complete" and result["policy"] == "B"
    assert 1 < result["tool_calls"] <= 5
    assert set(result) == {"status", "text", "policy", "skill_digest", "tool_calls"}
    calls = observed.await_args_list
    assert calls[0].args[0] == "get_changes"
    assert all(call.args[1]["read_pin"] == "fixture-pin" for call in calls[1:])
    engine.dispose.assert_awaited_once()


async def test_operator_preview_cannot_bypass_denied_reader(monkeypatch):
    engine = Mock(dispose=AsyncMock())
    reader = AsyncMock(return_value={"status": "denied"})
    monkeypatch.setattr(preview, "configured_database", lambda: (engine, reader))
    result = await preview.preview(
        ReportRequest(skill="daily-research", start=START, end=END, trigger="preview")
    )
    assert result["status"] == "denied" and result["tool_calls"] == 1
    engine.dispose.assert_awaited_once()


def test_preview_validation_does_not_echo_private_input(monkeypatch, capsys):
    monkeypatch.setattr(preview.sys, "argv", ["discovery-preview"])
    monkeypatch.setattr(preview.sys, "stdin", Mock(buffer=io.BytesIO(b'{"secret":"PRIVATE"}')))
    with pytest.raises(SystemExit) as exc:
        preview.main()
    assert str(exc.value) == "Discovery preview unavailable or invalid"
    assert not capsys.readouterr().out
