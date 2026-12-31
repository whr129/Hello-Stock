import asyncio
import json

import httpx
import pytest

from news_agent.alerts.decision import (
    MATERIALITY_LEVELS,
    JevClient,
    JevConfig,
    JevError,
)


def _choice(selected, options):
    return {
        "type": "choice",
        "choice": selected,
        "confidence": 1.0,
        "probabilities": {option: float(option == selected) for option in options},
    }


def _response(*, sentiments=()):
    answers = {
        "delivery": _choice("immediate_alert", ["immediate_alert", "daily_report", "ignore"]),
        "event_type": _choice(
            "guidance",
            [
                "earnings",
                "guidance",
                "m_and_a",
                "regulation",
                "bankruptcy",
                "macro",
                "sentiment_shift",
                "other",
            ],
        ),
        "reason": _choice(
            "material_new_event",
            [
                "material_new_event",
                "sentiment_shift",
                "routine_update",
                "insufficient_evidence",
                "stale_or_duplicate",
            ],
        ),
        "materiality": {
            "type": "score",
            "score": 2.0,
            "confidence": 1.0,
            "probabilities": {"0": 0.0, "1": 0.0, "2": 1.0, "3": 0.0},
            "legend": {str(i): text for i, text in enumerate(MATERIALITY_LEVELS)},
        },
    }
    for i, sentiment in enumerate(sentiments):
        answers[f"sentiment_{i}"] = _choice(
            sentiment, ["positive", "negative", "neutral", "mixed", "unknown"]
        )
    return {
        "model": "typesafe/jev-1.14-20261014",
        "answers": answers,
        "usage": {"input_tokens": 1000, "output_tokens": 70, "cost": 0.000042},
        "id": "test-request",
        "provider": "TypeSafe",
    }


async def test_decision_keeps_ticker_attribution_usage_and_probabilities():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=_response(sentiments=["negative", "positive"]))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        decision = await JevClient(JevConfig(api_key="secret"), client=http).assess(
            {"article": "Guidance changed", "source_verified": True}, tickers=["AMD", "NVDA"]
        )
    payload = json.loads(requests[0].content)
    assert str(requests[0].url) == "https://openrouter.ai/api/alpha/decisions"
    assert requests[0].headers["authorization"] == "Bearer secret"
    assert payload["model"] == "typesafe/jev-1.14"
    assert "AMD" in payload["questions"]["sentiment_0"]["instructions"]
    assert decision.delivery == "immediate_alert"
    assert decision.sentiments == {"AMD": "negative", "NVDA": "positive"}
    assert decision.usage.cost_usd == pytest.approx(0.000042)
    assert decision.usage.input_tokens == 1000
    assert decision.probabilities["delivery"]["immediate_alert"] == 1
    assert decision.model == "typesafe/jev-1.14-20261014"
    assert decision.attempts == 1


async def test_permanent_errors_are_not_retried_or_leaked():
    status = 401
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(status, json={"error": "secret credential and article body"})

    config = JevConfig(api_key="secret", retry_backoff_seconds=0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(JevError) as error:
            await JevClient(config, client=http).assess({"article": "sample"})
    assert calls == 1
    assert error.value.status_code == status
    assert error.value.retryable is False
    assert "secret" not in str(error.value)
    assert "article body" not in str(error.value)
    assert "secret" not in repr(config)


async def test_transient_error_retries_once_and_preserves_attempt_count():
    status = 503
    responses = [httpx.Response(status), httpx.Response(200, json=_response())]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: responses.pop(0))
    ) as http:
        decision = await JevClient(
            JevConfig(api_key="secret", retry_backoff_seconds=0), client=http
        ).assess({"article": "sample"})
    assert decision.attempts == 2
    assert not responses


async def test_retry_after_header_is_honored_within_total_deadline(monkeypatch):
    waits = []

    async def sleep(delay):
        waits.append(delay)

    monkeypatch.setattr("news_agent.alerts.decision.asyncio.sleep", sleep)
    responses = [
        httpx.Response(429, headers={"Retry-After": "2"}),
        httpx.Response(200, json=_response()),
    ]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: responses.pop(0))
    ) as http:
        await JevClient(JevConfig(api_key="secret"), client=http).assess({})
    assert waits == [2]


def _bad_response(case):
    payload = _response()
    if case == "score":
        payload["answers"]["materiality"]["score"] = 0
    else:
        payload["usage"]["input_tokens"] = -1
    return payload


@pytest.mark.parametrize(
    "case",
    ["score", "usage"],
)
async def test_malformed_decision_is_rejected_without_retry(case):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_bad_response(case))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(JevError, match="invalid_response") as error:
            await JevClient(JevConfig(api_key="secret"), client=http).assess({})
    assert calls == 1
    if case != "usage":
        assert error.value.usage.cost_usd == pytest.approx(0.000042)


async def test_missing_cost_retains_explicit_token_based_estimate():
    payload = _response()
    del payload["usage"]["cost"]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    ) as http:
        result = await JevClient(JevConfig(api_key="secret"), client=http).assess({})
    assert result.usage.cost is None
    assert result.usage.cost_usd == pytest.approx(0.000042)


async def test_redirect_does_not_forward_credentials():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://other.example/collect"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(JevError):
            await JevClient(JevConfig(api_key="secret"), client=http).assess({})
    assert calls == ["https://openrouter.ai/api/alpha/decisions"]


async def test_total_deadline_bounds_provider_and_preserves_cancellation():
    entered = asyncio.Event()

    async def handler(request):
        entered.set()
        await asyncio.Event().wait()

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(JevError, match="timeout"):
            await JevClient(JevConfig(api_key="secret", timeout_seconds=0.01), client=http).assess(
                {}
            )
        task = asyncio.create_task(JevClient(JevConfig(api_key="secret"), client=http).assess({}))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def test_independently_rounded_live_materiality_scores_are_accepted():
    score, probabilities = (2.78, {"0": 0.0, "1": 0.0, "2": 0.2, "3": 0.8})
    payload = _response()
    payload["answers"]["materiality"].update(score=score, probabilities=probabilities)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    ) as http:
        async with JevClient(JevConfig(api_key="test"), client=http) as client:
            decision = await client.assess({"synthetic": True})
    assert decision.materiality == score
    assert decision.probabilities["materiality"] == probabilities


def test_probability_rounding_tolerance_tracks_category_count():
    from news_agent.alerts.decision import _probabilities

    # Eight exact .125 bins may independently round up to .13.
    eight = {str(index): 0.13 for index in range(8)}
    _probabilities(eight, set(eight))
    three = {str(index): 0.33 for index in range(3)}
    _probabilities(three, set(three))
    with pytest.raises(ValueError):
        _probabilities({str(index): 0.34 for index in range(3)}, set(three))
    with pytest.raises(ValueError):
        _probabilities({str(index): 0.14 for index in range(8)}, set(eight))
