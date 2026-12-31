import pytest
from pydantic import ValidationError

from news_agent.harness.config import MCPServerConfig


def test_mcp_credentials_are_references_and_endpoint_cannot_contain_secrets():
    config = MCPServerConfig.model_validate(
        {
            "url_env": "MARKET_MCP_URL",
            "allowed_tools": ["quote"],
            "tool_policy": {"quote": {"effect": "read"}},
            "auth": {"mode": "bearer_env", "token_env": "MCP_TOKEN"},
        }
    )
    assert (
        config.endpoint({"MARKET_MCP_URL": "https://example.com/mcp"}) == "https://example.com/mcp"
    )
    with pytest.raises(ValueError):
        config.endpoint({"MARKET_MCP_URL": "https://example.com/mcp?token=secret"})
    with pytest.raises(ValueError):
        config.endpoint({})
    with pytest.raises(ValidationError):
        MCPServerConfig.model_validate({"url": "https://secret@example.com/mcp"})
    with pytest.raises(ValidationError):
        MCPServerConfig.model_validate(
            {"url": "https://example.com/mcp", "allowed_tools": ["write"]}
        )
