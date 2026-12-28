from unittest.mock import AsyncMock

import pytest
from starlette.testclient import TestClient

from news_agent.discovery.mcp_server import build_app, build_server
from news_agent.discovery.reads import TOOLS
from news_agent.v2.mcp_server import build_app as legacy_app


def test_catalog_separation_and_auth():
    old = "V" * 40
    new = "D" * 40
    legacy = legacy_app(AsyncMock(), (old,))
    with pytest.raises(ValueError):
        build_app(AsyncMock(), (old,), legacy=legacy)
    app = build_app(AsyncMock(), (new,), legacy=legacy)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        for path, allowed, other, n in (("/mcp", old, new, 5), ("/discovery/mcp", new, old, 7)):
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
            headers = {
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            }
            for auth in ("", other):
                response = client.post(
                    path, json=body, headers=headers | {"Authorization": "Bearer " + auth}
                )
                assert response.status_code == 401
            headers["Authorization"] = "Bearer " + allowed
            assert (
                client.post(
                    path, json=body, headers=headers | {"Origin": "https://evil.invalid"}
                ).status_code
                == 403
            )
            tools = client.post(path, json=body, headers=headers).json()["result"]["tools"]
            assert len(tools) == n
            if n == 7:
                assert set(TOOLS) == {t["name"] for t in tools}
                assert all(t["annotations"]["readOnlyHint"] for t in tools)


async def test_catalog_does_not_leak_errors():
    server = build_server(AsyncMock(side_effect=RuntimeError("sensitive marker")))
    result = await server.call_tool("get_events", {})
    assert "sensitive marker" not in str(result)
    assert result.structured_content["status"] == "unavailable"
