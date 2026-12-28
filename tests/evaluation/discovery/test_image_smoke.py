"""Run with pytest or pipe this file into the built image with networking disabled."""

import asyncio
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

import httpx2

from news_agent.discovery.mcp_server import build_app
from news_agent.discovery.reads import TOOLS
from news_agent.discovery.reports import ReportRequest, run_report
from news_agent.discovery.skills import CATALOG, harness_reader
from news_agent.harness.config import MCPServerConfig
from news_agent.harness.mcp import MCPAdapter


async def test_image_skills_and_triggers() -> None:
    token = token_urlsafe(32)
    end = datetime(2026, 5, 11, tzinfo=UTC)
    count = 0

    async def fixture(tool, args):
        nonlocal count
        count += 1
        assert tool in TOOLS and args["as_of"] == end.isoformat()
        row = dict(
            id="order",
            title="Order disclosed",
            eligible=True,
            refs=["fixture"],
            risk="Unconfirmed customer",
            question="When are shipments expected?",
        )
        return dict(
            status="ok",
            read_pin="synthetic",
            items=[] if tool == "get_changes" else [row],
            corrections=[],
            corrections_complete=True,
        )

    app = build_app(fixture, (token,))
    config = MCPServerConfig.model_validate(
        dict(
            url="http://127.0.0.1:8000/discovery/mcp",
            required=True,
            allowed_tools=list(TOOLS),
            tool_policy={name: dict(effect="read", idempotent=True) for name in TOOLS},
            auth=dict(mode="bearer_env", token_env="FIXTURE"),
        )
    )
    async with (
        app.router.lifespan_context(app),
        MCPAdapter(
            "discovery",
            config,
            principal="fixture",
            environ={"FIXTURE": token},
            http_transport=httpx2.ASGITransport(app=app),
        ) as adapter,
    ):
        specs = adapter.capabilities()
        assert len(specs) == 7 and len(CATALOG) == 5
        for skill in CATALOG:

            def reader(name=skill):
                return harness_reader(name, "fixture", specs)

            args = {}
            if skill in {"company-research", "theme-research"}:
                args["subject"] = "Example"
            if skill == "research-followup":
                args["references"] = ("fixture",)
            request = ReportRequest(skill=skill, start=end - timedelta(days=7), end=end, **args)
            report = await run_report(request, reader())
            assert report.status == "complete" and "Order disclosed" in report.text, report.status
            if skill in {"daily-research", "weekly-review"}:
                scheduled = await run_report(
                    request.model_copy(update={"trigger": "scheduled"}), reader()
                )
                assert report == scheduled
    assert count == 13
    print("Passed 5 requested and 2 scheduled plans through 13 in-process MCP calls.")


if __name__ == "__main__":
    asyncio.run(test_image_skills_and_triggers())
