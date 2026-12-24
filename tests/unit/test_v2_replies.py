import pytest

from news_agent.evaluation.v2_replies import run_suite


@pytest.mark.asyncio
async def test_mocked_reply_suite_uses_all_cases_without_paid_calls_or_sends():
    result = await run_suite()
    assert len(result["cases"]) == 7
    assert all(case["passed"] for case in result["cases"])
    assert result["paid_calls"] == result["telegram_sends"] == 0


@pytest.mark.asyncio
async def test_suite_detects_lost_evidence_provenance(monkeypatch):
    monkeypatch.setattr("news_agent.v2.telegram.event_text", lambda *a, **k: "Uncited claims")
    with pytest.raises(AssertionError):
        await run_suite()
