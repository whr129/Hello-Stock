from unittest.mock import AsyncMock

import pytest
from starlette.testclient import TestClient

from news_agent.v2.mcp_server import build_app, build_server
from news_agent.v2.reads import TOOLS

TOKEN = "synthetic-test-token-" + "a" * 32


def headers(token=TOKEN):
    return {
        "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }


async def test_real_sdk_registers_only_public_reads_and_passes_flat_arguments():
    reader = AsyncMock(return_value={"status": "ok", "items": [], "run_id": 1})
    server = build_server(reader)
    tools = await server.list_tools()
    assert {t.name for t in tools} == set(TOOLS)
    for tool in tools:
        assert tool.annotations.read_only_hint
        assert not tool.annotations.destructive_hint
    result = await server.call_tool(
        "get_event_evidence", {"run_id": 1, "event_id": 10, "revision": 2}
    )
    assert not result.is_error
    reader.assert_awaited_once_with(
        "get_event_evidence", {"run_id": 1, "event_id": 10, "revision": 2, "limit": 20, "offset": 0}
    )
    page = {"ticker": "TEST", "newest_first": True, "run_id": 1, "offset": 5, "limit": 5}
    result = await server.call_tool("get_company_timeline", page)
    assert not result.is_error
    assert all(reader.await_args.args[1][k] == v for k, v in page.items())


def test_http_auth_origin_initialization_and_tool_discovery():
    reader = AsyncMock(return_value={"status": "ok", "items": [], "run_id": 1})
    app = build_app(reader, (TOKEN, "b" * 40))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        init = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "synthetic", "version": "1"},
            },
        }
        assert client.post("/mcp", json=init).status_code == 401
        assert client.post("/mcp", json=init, headers=headers("wrong")).status_code == 401
        assert client.get("/mcp").status_code == 401
        bad = headers()
        bad["Origin"] = "https://untrusted.example"
        assert client.post("/mcp", json=init, headers=bad).status_code == 403
        response = client.post("/mcp", json=init, headers=headers())
        assert response.status_code == 200
        assert response.json()["result"]["serverInfo"]["name"] == "hello-stock-public-research"
        listing = client.post(
            "/mcp",
            headers=headers("b" * 40),
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/list",
                "params": {},
            },
        )
        assert {t["name"] for t in listing.json()["result"]["tools"]} == set(TOOLS)
    reader.assert_not_awaited()


async def test_provider_or_database_errors_do_not_disclose_details():
    reader = AsyncMock(side_effect=RuntimeError("postgres://user:SECRET@private-host/db"))
    result = await build_server(reader).call_tool("get_market_changes", {})
    assert "SECRET" not in str(result)
    assert "unavailable" in str(result)


def test_missing_or_short_tokens_fail_closed():
    with pytest.raises(ValueError):
        build_app(AsyncMock(), ())
    with pytest.raises(ValueError):
        build_app(AsyncMock(), ("weak",))


async def test_bot_sdk_read_over_authenticated_http(monkeypatch):
    import httpx2

    from news_agent.settings import Settings
    from news_agent.v2.client import read_tool

    expected = {"status": "ok", "run_id": 7, "items": []}
    reader = AsyncMock(return_value=expected)
    app = build_app(reader, (TOKEN,))
    monkeypatch.setattr(httpx2, "AsyncHTTPTransport", lambda **kw: httpx2.ASGITransport(app=app))
    settings = Settings(_env_file=None, v2_mcp_token=TOKEN)
    async with app.app.router.lifespan_context(app.app):
        actual = await read_tool(settings, "get_market_changes", {"run_id": 7})
    assert actual == expected
    assert reader.await_args.args[1]["run_id"] == 7
