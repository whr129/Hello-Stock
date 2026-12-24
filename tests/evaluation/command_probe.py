"""Run the command benchmark on a fresh, migrated local research_basic_eval database."""

import argparse
import asyncio
import json
import os

from sqlalchemy import text
from sqlalchemy.engine import make_url

from news_agent.app.supervisor import build_supervisor_graph
from news_agent.evaluation.v2_replies import judge_cases
from news_agent.settings import Settings, get_settings
from news_agent.storage.database import create_session_factory

EXPECTATIONS = {
    "/help": "Summarize available features and how to get help.",
    "/skills": "List current commands, including source management and V2 research.",
    "/sources": "Show sources or an empty configuration, no invented subscriptions.",
    "/sourcehealth": (
        "Describe source availability, or explicitly note that there are no monitored feeds."
    ),
    "/alerts": (
        "Show recent alert status including zero activity or explicit gaps, no fabricated alerts."
    ),
    "/runtime": "Report recent runtime status or explain that no runs are available.",
    "/memory": "Explain saved memories or explicitly state none are available.",
    "/forget": "With no memory id, explain correct use without deleting anything.",
    "/refreshreport": "If no completed refresh exists explain that and avoid invented results.",
    "/job": "Give usage when job id is absent or state the need for an id.",
    "/trace": "Give usage when run id is absent or state the need for an id.",
    "/step": "Give usage when run id and name are absent or state the need for both.",
}
EVIDENCE = (
    "Synthetic command test in a clean temporary database with no "
    "configured feeds or history. Only command test runs are recorded. "
    "The supervisor is in deterministic mode."
)


async def probe() -> list[dict]:
    url = os.environ["NEWS_AGENT_TEST_DATABASE_URL"]
    target = make_url(url)
    if (
        target.host not in {"localhost", "127.0.0.1"}
        or target.database != "research_basic_eval"
        or target.query
    ):
        raise ValueError("Only a dedicated local research_basic_eval database is allowed")
    settings = Settings(_env_file=None, database_url=url, openai_api_key="", telegram_bot_token="")
    sessions = create_session_factory(settings)
    try:
        async with sessions() as session:
            occupied = await session.scalar(
                text(
                    "SELECT EXISTS (SELECT 1 FROM users UNION ALL SELECT 1 FROM sources "
                    "UNION ALL SELECT 1 FROM runtime_runs UNION ALL SELECT 1 FROM job_runs "
                    "UNION ALL SELECT 1 FROM runtime_alerts "
                    "UNION ALL SELECT 1 FROM long_term_memories)"
                )
            )
            if occupied:
                raise ValueError("A newly migrated, empty test database is required")
        graph = build_supervisor_graph(sessions, settings)
        results = []
        for i, (prompt, expected) in enumerate(EXPECTATIONS.items(), 800010):
            response = await graph.ainvoke(
                {"telegram_user_id": i, "chat_id": i, "message_text": prompt}
            )
            answer = response.get("final_response") or response.get("response", "")
            if not isinstance(answer, str) or not 0 < len(answer) < 3800:
                raise ValueError(f"Invalid response for {prompt}")
            results.append(
                dict(
                    case=prompt[1:],
                    prompt=prompt,
                    expected=expected,
                    answer=answer,
                    evidence=EVIDENCE,
                )
            )
        return results
    finally:
        await sessions.kw["bind"].dispose()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-judge", action="store_true")
    args = parser.parse_args()
    key = get_settings().openai_api_key if args.live_judge else None
    if args.live_judge and not key:
        parser.error("A configured OpenAI key is required for the live judge")
    cases = await probe()
    print(json.dumps(cases, indent=2))
    if key:
        result = await judge_cases(cases, key)
        print(json.dumps(result, indent=2))
        if not result["passed"]:
            raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
