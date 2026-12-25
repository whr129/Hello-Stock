import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.agent.reflection import ReflectionService
from news_agent.settings import Settings


async def test_reflection_preserves_valid_correction_and_bounds_model_text() -> None:
    service = ReflectionService(Settings(_env_file=None, openai_api_key="test"))
    content = json.dumps(
        {
            "verdict": "retry",
            "reason": "r" * 600,
            "corrected_agent": "research",
            "retry_hint": "x" * 600,
        }
    )
    choice = SimpleNamespace(message=SimpleNamespace(content=content))
    service.client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(choices=[choice])
    )

    decision = await service.reflect({"message_text": "what is AAPL doing?"})

    request = service.client.chat.completions.create.await_args.kwargs
    assert request["model"] == "gpt-6-luna"
    assert request["reasoning_effort"] == "none"
    assert decision.verdict == "retry"
    assert decision.corrected_agent == "research"
    assert decision.retry_hint == "x" * 500
    assert decision.reason == "r" * 500


async def test_reflection_service_without_client_passes_unavailable() -> None:
    service = ReflectionService(Settings(openai_api_key=""))

    decision = await service.reflect({"message_text": "what is AAPL doing?"})

    assert decision.verdict == "pass"
    assert decision.status == "unavailable"


async def test_reflection_rejects_unknown_agent_without_retrying() -> None:
    service = ReflectionService(Settings(openai_api_key="test"))
    content = '{"verdict":"retry","reason":"wrong route","corrected_agent":"news"}'
    choice = SimpleNamespace(message=SimpleNamespace(content=content))
    service.client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(choices=[choice])
    )

    decision = await service.reflect({"message_text": "what is AAPL doing?"})

    assert decision.verdict == "pass"
    assert decision.status == "unavailable"


@pytest.mark.parametrize("budget", ["turns", "tokens"])
async def test_reflection_cannot_request_model_after_shared_budget_exhausted(budget):
    from news_agent.harness import CapabilityRegistry, Executor, HarnessConfig
    from news_agent.harness.config import ProfileConfig
    from news_agent.harness.runtime import Runtime, runtime_scope

    class Completions:
        async def create(self, **kwargs):
            pytest.fail("Exhausted reflection must not call the provider")

    executor = Executor(CapabilityRegistry())
    context = executor.context(principal="fixture", allowed_capabilities=set())
    setattr(context.budget, budget, getattr(context.budget, f"max_{budget}"))
    service = ReflectionService(Settings(_env_file=None, openai_api_key=""))
    service.client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    with runtime_scope(Runtime(executor, context, HarnessConfig(), ProfileConfig(), {})):
        decision = await service.reflect({"message_text": "research"})
    assert decision.status == "budget_exceeded"
    assert decision.verdict == "pass"
