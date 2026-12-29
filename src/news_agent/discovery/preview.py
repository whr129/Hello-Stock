"""Read one JSON ReportRequest from stdin and print a private, deterministic preview."""

import argparse
import asyncio
import json
import sys

from news_agent.discovery.mcp_server import build_server, configured_database
from news_agent.discovery.reports import ReportRequest, run_report


async def preview(request: ReportRequest) -> dict:
    if request.trigger != "preview":
        raise ValueError("Operator command requires a preview request")
    engine, reader = configured_database()
    try:
        server = build_server(reader)

        async def read(tool: str, args: dict) -> dict:
            result = await server.call_tool(tool, args)
            return result.structured_content if not result.is_error else {"status": "unavailable"}

        result = await run_report(request, read)
        return {
            "status": result.status,
            "text": result.text,
            "policy": result.policy,
            "skill_digest": result.skill_digest,
            "tool_calls": len(result.calls),
        }
    finally:
        await engine.dispose()


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        payload = sys.stdin.buffer.read(16385)
        if len(payload) > 16384:
            raise ValueError("Request too large")
        request = ReportRequest.model_validate_json(payload)
        result = asyncio.run(preview(request))
    except Exception:
        # Private input, credentials and SQL details must never reach diagnostics.
        raise SystemExit("Discovery preview unavailable or invalid") from None
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    if result["status"] != "complete":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
