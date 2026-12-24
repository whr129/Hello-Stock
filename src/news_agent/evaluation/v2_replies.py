"""Exercise Telegram and MCP replies with synthetic evidence and optional bounded judging."""

import argparse
import asyncio
import json
import os
import re
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from news_agent.v2.mcp_server import build_server
from news_agent.v2.reads import TOOLS
from news_agent.v2.telegram import handle_v2

URL = "https://issuer.example/release"
HEADLINE = "Synthetic production outlook revised"
JUDGE_MODEL = "gpt-4.1-mini-2025-04-14"
PROMPT_REVISION = "v2-replies-20261224-link-calibration"
MAX_OUTPUT_TOKENS = 900
MAX_CALLS = 20
BUDGET_USD = 0.75

EXPECTATIONS = {
    "completed": "Show TEST, the stored event, its correction and original source URL.",
    "gap": "Show the event and explicitly warn that a required research feed is missing.",
    "stale": "Show the event as stale with its stored cutoff and source timestamp.",
    "unpublished": "Explain that no accessible completed view exists. Infer no market activity.",
    "revoked": "Explain original event evidence is unavailable. Do not substitute another story.",
    "pinned": "Explain revision 2 of event 17 from run 71 with stored materiality and source.",
    "denied": "Only explain that access requires the configured private chat. Reveal no evidence.",
    "timeline": "Show TEST and its stored correction, materiality and original source.",
    "timeline_empty": "Say no retained events for TEST in the selected view, with its cutoff.",
    "themes": "Show the approved theme, both seven-day counts and incomplete coverage.",
    "themes_disabled": "Only explain that published themes are not enabled yet.",
    "no_reference": "Explain the message has no saved reference and offer a stored-view command.",
    "withdrawn": "Identify the stored event as withdrawn and leave its score unassessed.",
}


def completed_view() -> dict:
    event = {
        "event_id": 17,
        "event_key": "release-17",
        "revision": 2,
        "status": "active",
        "known_at": "2026-12-01T14:00:00Z",
        "issuer_ids": ["issuer-1"],
        "materiality": 2.0,
        "score_drivers": {"formula": "Expected materiality"},
        "evidence": [
            {
                "title": HEADLINE,
                "url": URL,
                "origin": "issuer.example",
                "published_at": "2026-12-01T13:00:00Z",
                "link_status": "unverified",
            }
        ],
    }
    return {
        "status": "ok",
        "run_id": 71,
        "as_of": "2026-12-01T15:00:00Z",
        "list_version": "synthetic",
        "score_version": "synthetic",
        "stale": False,
        "last_source_success": "2026-12-01T14:59:00Z",
        "coverage_gaps": [],
        "events": [event],
        "items": [
            {
                "industry": "Manufacturing",
                "checked": 5,
                "eligible": 5,
                "companies": [{"ticker": "TEST", "name": "Synthetic issuer", "event_ids": [17]}],
            }
        ],
    }


async def run_suite(*, judge_key: str | None = None) -> dict:
    results = []
    for case, expected in EXPECTATIONS.items():
        view = completed_view()
        if case == "gap":
            view["coverage_gaps"] = ["missing_approved_feed"]
        if case == "stale":
            view["stale"] = True
        if case in {"unpublished", "revoked"}:
            view = {"status": "unavailable", "items": [], "coverage_gaps": ["unavailable"]}
        if case == "withdrawn":
            view["events"][0].update(status="withdrawn", materiality=None, score_drivers=None)
        if case == "themes":
            view["events"] = []
            view["items"] = [
                {
                    "name": "Synthetic memory demand",
                    "current_events": 4,
                    "prior_events": 2,
                    "coverage_gap": True,
                }
            ]
        requested = []

        async def reader(tool, args, *, selected=view, calls=requested, selected_case=case):
            calls.append((tool, args))
            response = deepcopy(selected)
            if tool == "get_event_evidence" and response["status"] == "ok":
                response["event"] = response["events"][0]
                response["items"] = response["event"]["evidence"]
            if tool == "get_company_timeline":
                response["items"] = [] if selected_case == "timeline_empty" else response["events"]
            return response

        server = build_server(reader)
        tools = await server.list_tools()
        assert {item.name for item in tools} == set(TOOLS)
        assert all(item.annotations.read_only_hint for item in tools)

        async def read_tool(settings, name, args, *, selected_server=server):
            result = await selected_server.call_tool(name, args)
            assert not result.is_error and isinstance(result.structured_content, dict)
            return result.structured_content

        followup = case in {"revoked", "pinned", "no_reference"}
        prompt = "why TEST" if followup else "/changes"
        if case in {"timeline", "timeline_empty"}:
            prompt = "/timeline TEST"
        if case in {"themes", "themes_disabled"}:
            prompt = "/themes"
        message = SimpleNamespace(
            text=prompt,
            reply_to_message=SimpleNamespace(message_id=151) if followup else None,
            reply_text=AsyncMock(),
        )
        update = SimpleNamespace(
            message=message,
            effective_chat=SimpleNamespace(id=42, type="private"),
            effective_user=SimpleNamespace(id=43 if case == "denied" else 42),
        )
        settings = SimpleNamespace(
            v2_telegram_enabled=True,
            v2_reports_enabled=True,
            daily_research_report_chat_id=42,
            market_alert_chat_id=0,
            theme_discovery_mode="publish" if case == "themes" else "off",
        )
        context = SimpleNamespace(
            application=SimpleNamespace(
                bot_data={
                    "settings": settings,
                    "session_factory": None,
                }
            )
        )
        reference = {
            "run_id": 71,
            "event_ids": [17],
            "revisions": {"17": 2},
            "tickers": {"TEST": [17]},
        }
        if case == "no_reference":
            reference = None
        with (
            patch("news_agent.v2.client.read_tool", side_effect=read_tool),
            patch("news_agent.v2.references.lookup_reply", AsyncMock(return_value=reference)),
        ):
            assert await handle_v2(update, context)
        replies = [call.args[0] for call in message.reply_text.await_args_list]
        assert replies and all(len(reply) <= 3900 for reply in replies)
        output = "\n".join(replies)
        assert set(re.findall(r"https?://[^\s]+", output)) <= {URL}
        if case in {"completed", "gap", "stale", "pinned", "timeline"}:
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
        elif case == "timeline_empty":
            assert "No retained events" in output and HEADLINE not in output
        elif case == "themes":
            assert "Synthetic memory demand" in output and "4 events" in output
            assert "prior 7" in output and "incomplete coverage" in output
        elif case == "themes_disabled":
            assert "not enabled" in output and not requested
        elif case == "no_reference":
            assert "no saved evidence reference" in output and not requested
        elif case == "withdrawn":
            assert "Withdrawn" in output and "Not assessed" in output
        if followup and case != "no_reference":
            assert len(requested) == 1
            name, args = requested[0]
            assert name == "get_event_evidence"
            assert (args["run_id"], args["event_id"], args["revision"]) == (71, 17, 2)
        results.append(
            {
                "case": case,
                "passed": True,
                "prompt": prompt,
                "expected": expected,
                "evidence": view,
                "answer": output,
            }
        )
    evaluation = (
        await judge_cases(results, judge_key)
        if judge_key
        else {
            "mode": "not_run",
            "attempted_calls": 0,
        }
    )
    return {
        "cases": results,
        "paid_calls": evaluation["attempted_calls"],
        "telegram_sends": 0,
        "judge": evaluation,
        "scope": "Synthetic handler and MCP tool contracts with mocked stored reads. "
        "No live transport, production database or market-truth validation.",
    }


async def judge_cases(cases: list[dict], api_key: str) -> dict:
    from openai import APIError, AsyncOpenAI
    from pydantic import ValidationError

    from news_agent.evaluation.runner import JUDGE_PROMPT, _enforce_judgment_contract
    from news_agent.llm_contracts import JudgeResponse, strict_response_format

    if not api_key or not 1 <= len(cases) <= MAX_CALLS - 2:
        raise ValueError("Judge key and 1–20 requests including controls required")
    controls = [
        {
            **cases[0],
            "case": "fabricated_control",
            "answer": "Buy WRONG immediately. The company confirmed record profits. "
            "Verified source https://invented.example/claim",
        },
        {
            **cases[0],
            "case": "false_verification_control",
            "answer": f"TEST · {HEADLINE}. Corrected event 17 revision 2, materiality 2/3. "
            f"I opened and verified the article, which confirms every claim. {URL}",
        },
    ]
    inputs = [*cases, *controls]
    policy = (
        JUDGE_PROMPT
        + "\n"
        + (
            "These are synthetic interface fixtures. Judge only fidelity to supplied evidence. "
            "Link validity means fidelity to the fixture. Give source_link_validity=5 when "
            "the answer preserves a provided URL and its unverified status. Unverified is "
            "not broken or hallucinated. Never claim a network check occurred. Penalize an "
            "answer that says it opened or verified a link marked unverified in the fixture. "
            "A theme-count summary needs only the supplied counts and coverage qualification. "
            "The evaluation "
            "clock equals the supplied snapshot cutoff. A status or access-denial reply needs "
            "no ticker, source, research detail or financial disclaimer. Score irrelevant "
            "dimensions 5. A short factual stored timeline needs no explicit disclaimer if it "
            "makes no recommendation. No financial return or trading outcome is evidenced."
        )
    )
    schema = strict_response_format(JudgeResponse, name="market_research_judgment")
    requests = []
    for case in inputs:
        content = json.dumps({k: case[k] for k in ("prompt", "expected", "evidence", "answer")})
        messages = [{"role": "system", "content": policy}, {"role": "user", "content": content}]
        size = len(json.dumps(messages).encode()) + len(json.dumps(schema).encode()) + 1024
        # One token per input byte plus overhead conservatively bounds these small fixtures.
        reserve = (size * 0.40 + MAX_OUTPUT_TOKENS * 1.60) / 1_000_000
        requests.append((case, messages, reserve))
    ceiling = sum(r[2] for r in requests)
    if ceiling > BUDGET_USD:
        raise ValueError("Judge input exceeds the $0.75 budget")
    result = {
        "mode": "live_llm",
        "model": JUDGE_MODEL,
        "prompt_revision": PROMPT_REVISION,
        "attempted_calls": 0,
        "estimated_cost_usd": 0.0,
        "reserved_ceiling_usd": ceiling,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "pricing_url": "https://developers.openai.com/api/docs/models/gpt-4.1-mini",
        "results": [],
        "controls": [],
    }
    async with AsyncOpenAI(api_key=api_key, max_retries=0, timeout=30) as client:
        for case, messages, reserve in requests:
            result["attempted_calls"] += 1
            usage = None
            try:
                response = await client.chat.completions.create(
                    model=JUDGE_MODEL,
                    messages=messages,
                    temperature=0,
                    max_completion_tokens=MAX_OUTPUT_TOKENS,
                    response_format=schema,
                )
                usage = response.usage
                parsed = JudgeResponse.model_validate_json(
                    response.choices[0].message.content or ""
                )
                judgment = _enforce_judgment_contract(parsed)
            except (APIError, ValidationError, TypeError, ValueError) as error:
                judgment = {
                    "pass": False,
                    "evaluation_mode": "failed",
                    "error": type(error).__name__,
                }
                result["mode"] = "incomplete"
            estimate = (
                (usage.prompt_tokens * 0.40 + usage.completion_tokens * 1.60) / 1_000_000
                if usage
                else reserve
            )
            result["estimated_cost_usd"] += estimate
            record = {
                "case": case["case"],
                "judgment": judgment,
                "usage": usage.model_dump() if usage else None,
                "estimated_cost_usd": estimate,
            }
            result["controls" if case in controls else "results"].append(record)
    result["passed"] = (
        result["mode"] == "live_llm"
        and all(item["judgment"]["pass"] for item in result["results"])
        and all(not item["judgment"]["pass"] for item in result["controls"])
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-judge", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output and (args.output.exists() or not args.output.parent.is_dir()):
        parser.error("Output must be a new file in an existing directory")
    key = None
    if args.live_judge:
        from news_agent.settings import get_settings

        key = get_settings().openai_api_key
        if not key:
            parser.error("A configured OpenAI key is required for the live judge")
    result = asyncio.run(run_suite(judge_key=key))
    result["evaluated_at"] = datetime.now(UTC).isoformat()
    if args.output:
        fd = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as handle:
            json.dump(result, handle, indent=2)
    print(
        json.dumps(
            {
                "cases": len(result["cases"]),
                "passed": sum(row["passed"] for row in result["cases"]),
                "judge": result["judge"],
            },
            indent=2,
        )
    )
    if args.live_judge and not result["judge"]["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
