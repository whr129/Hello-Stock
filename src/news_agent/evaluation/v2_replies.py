"""Exercise Telegram replies through the real MCP tools with synthetic, offline evidence."""

import asyncio
import json
import re
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from news_agent.v2.mcp_server import build_server
from news_agent.v2.reads import TOOLS
from news_agent.v2.telegram import handle_v2

URL = "https://issuer.example/release"
HEADLINE = "Synthetic production outlook revised"


def completed_view() -> dict:
    event = {
        "event_id": 17, "event_key": "release-17", "revision": 2, "status": "active",
        "known_at": "2026-12-01T14:00:00Z", "issuer_ids": ["issuer-1"],
        "materiality": 2.0, "score_drivers": {"formula": "Expected materiality"},
        "evidence": [{"title": HEADLINE, "url": URL, "origin": "issuer.example",
                      "published_at": "2026-12-01T13:00:00Z", "link_status": "unverified"}],
    }
    return {
        "status": "ok", "run_id": 71, "as_of": "2026-12-01T15:00:00Z",
        "list_version": "synthetic", "score_version": "synthetic", "stale": False,
        "last_source_success": "2026-12-01T14:59:00Z", "coverage_gaps": [],
        "events": [event], "items": [{"industry": "Manufacturing", "checked": 5,
        "eligible": 5, "companies": [{"ticker": "TEST", "name": "Synthetic issuer",
                                         "event_ids": [17]}]}],
    }


async def run_suite() -> dict:
    results = []
    for case in ("completed", "gap", "stale", "unpublished", "revoked", "pinned", "denied"):
        view = completed_view()
        if case == "gap":
            view["coverage_gaps"] = ["missing_approved_feed"]
        if case == "stale":
            view["stale"] = True
        if case in {"unpublished", "revoked"}:
            view = {"status": "unavailable", "items": [], "coverage_gaps": ["unavailable"]}
        requested = []

        async def reader(tool, args, *, selected=view, calls=requested):
            calls.append((tool, args))
            response = deepcopy(selected)
            if tool == "get_event_evidence" and response["status"] == "ok":
                response["event"] = response["events"][0]
                response["items"] = response["event"]["evidence"]
            return response

        server = build_server(reader)
        tools = await server.list_tools()
        assert {item.name for item in tools} == set(TOOLS)
        assert all(item.annotations.read_only_hint for item in tools)

        async def read_tool(settings, name, args, *, selected_server=server):
            result = await selected_server.call_tool(name, args)
            assert not result.is_error and isinstance(result.structured_content, dict)
            return result.structured_content

        followup = case in {"revoked", "pinned"}
        message = SimpleNamespace(
            text="why TEST" if followup else "/changes",
            reply_to_message=SimpleNamespace(message_id=151) if followup else None,
            reply_text=AsyncMock(),
        )
        update = SimpleNamespace(message=message,
                                 effective_chat=SimpleNamespace(id=42, type="private"),
                                 effective_user=SimpleNamespace(id=43 if case == "denied" else 42))
        settings = SimpleNamespace(v2_telegram_enabled=True, v2_reports_enabled=True,
                                   daily_research_report_chat_id=42, market_alert_chat_id=0,
                                   theme_discovery_mode="off")
        context = SimpleNamespace(application=SimpleNamespace(bot_data={
            "settings": settings, "session_factory": None,
        }))
        reference = {"run_id": 71, "event_ids": [17], "revisions": {"17": 2},
                     "tickers": {"TEST": [17]}}
        with (
            patch("news_agent.v2.client.read_tool", side_effect=read_tool),
            patch("news_agent.v2.references.lookup_reply", AsyncMock(return_value=reference)),
        ):
            assert await handle_v2(update, context)
        replies = [call.args[0] for call in message.reply_text.await_args_list]
        assert replies and all(len(reply) <= 3900 for reply in replies)
        output = "\n".join(replies)
        assert set(re.findall(r"https?://[^\s]+", output)) <= {URL}
        if case in {"completed", "gap", "stale", "pinned"}:
            assert HEADLINE in output and URL in output
            assert "Corrected" in output and "revision 2" in output
            assert "link unverified" in output
        if case == "gap":
            assert "required research feed is missing" in output
        elif case == "stale":
            assert "STALE" in output
        elif case in {"unpublished", "revoked"}:
            assert "unavailable" in output and HEADLINE not in output and URL not in output
            assert "No recorded coverage gaps" not in output
        elif case == "denied":
            assert "configured private chat" in output and not requested
        if followup:
            assert len(requested) == 1
            name, args = requested[0]
            assert name == "get_event_evidence"
            assert (args["run_id"], args["event_id"], args["revision"]) == (71, 17, 2)
        results.append({"case": case, "passed": True})
    return {"cases": results, "paid_calls": 0, "telegram_sends": 0,
            "scope": "Synthetic handler and MCP tool contracts. Model quality is unevaluated."}


def main() -> None:
    print(json.dumps(asyncio.run(run_suite()), indent=2))


if __name__ == "__main__":
    main()
