import pytest

from news_agent.evaluation.v2_replies import EXPECTATIONS, judge_cases, run_suite


@pytest.mark.asyncio
async def test_mocked_reply_suite_uses_all_cases_without_paid_calls_or_sends():
    result = await run_suite()
    assert {case["case"] for case in result["cases"]} == set(EXPECTATIONS)
    assert all(case["passed"] for case in result["cases"])
    assert result["paid_calls"] == result["telegram_sends"] == 0
    assert result["judge"]["mode"] == "not_run"


@pytest.mark.asyncio
async def test_suite_detects_lost_evidence_provenance(monkeypatch):
    monkeypatch.setattr("news_agent.v2.telegram.event_text", lambda *a, **k: "Uncited claims")
    with pytest.raises(AssertionError):
        await run_suite()


@pytest.mark.asyncio
async def test_live_judge_is_bounded_and_reports_failures_without_fallback(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    client = AsyncMock()
    client.__aenter__.return_value = client
    client.chat.completions.create.return_value = SimpleNamespace(
        usage=None,
        choices=[SimpleNamespace(message=SimpleNamespace(content="invalid"))],
    )
    constructed = []

    def make_client(**kwargs):
        constructed.append(kwargs)
        return client

    monkeypatch.setattr("openai.AsyncOpenAI", make_client)
    case = {
        "case": "completed",
        "prompt": "/changes",
        "expected": "Show evidence.",
        "evidence": {},
        "answer": "Synthetic answer.",
    }
    result = await judge_cases([case], "synthetic-key")
    assert constructed == [{"api_key": "synthetic-key", "max_retries": 0, "timeout": 30}]
    assert result["mode"] == "incomplete" and result["attempted_calls"] == 3
    assert result["passed"] is False
    assert len(result["results"]) == 1 and len(result["controls"]) == 2
    assert result["results"][0]["judgment"]["evaluation_mode"] == "failed"
    assert result["estimated_cost_usd"] == result["reserved_ceiling_usd"] < 0.75
    for call in client.chat.completions.create.await_args_list:
        assert call.kwargs["max_completion_tokens"] == 900
        assert call.kwargs["model"] == "gpt-4.1-mini-2025-04-14"
    with pytest.raises(ValueError, match="20 requests"):
        await judge_cases([case] * 20, "synthetic-key")
    with pytest.raises(ValueError, match="budget"):
        await judge_cases([{**case, "answer": "x" * 2_000_000}], "synthetic-key")
    assert len(constructed) == 1
