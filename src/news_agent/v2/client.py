"""Telegram's fixed, read-only research connection."""

import asyncio

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from news_agent.harness.http import BoundedTransport
from news_agent.settings import Settings
from news_agent.v2.reads import TOOLS


async def read_tool(settings: Settings, tool: str, args: dict) -> dict:
    if tool not in TOOLS:
        raise ValueError("Unknown research read")
    return await _call(settings.v2_mcp_url, settings.v2_mcp_token.get_secret_value(), tool, args)


async def read_discovery(settings: Settings, tool: str, args: dict) -> dict:
    from news_agent.discovery.reads import TOOLS as DISCOVERY_TOOLS

    token = settings.telegram_research_token.get_secret_value()
    if tool not in DISCOVERY_TOOLS or token == settings.v2_mcp_token.get_secret_value():
        raise ValueError("Invalid discovery capability or credential")
    url = settings.v2_mcp_url.removesuffix("/mcp") + "/discovery/mcp"
    return await _call(url, token, tool, args)


async def _call(url: str, token: str, tool: str, args: dict) -> dict:
    if not token:
        raise RuntimeError("Research service unavailable")
    try:
        async with (
            asyncio.timeout(8),
            httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {token}"},
                follow_redirects=False,
                trust_env=False,
                transport=BoundedTransport(httpx2.AsyncHTTPTransport(trust_env=False), 4_194_304),
                timeout=6,
            ) as http,
        ):
            transport = streamable_http_client(url, http_client=http)
            async with Client(transport, read_timeout_seconds=6) as client:
                result = await client.call_tool(tool, args)
                if result.is_error or not isinstance(result.structured_content, dict):
                    raise RuntimeError("Invalid research response")
                return result.structured_content
    except Exception:
        raise RuntimeError("Research service unavailable") from None
