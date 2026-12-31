import asyncio

import pytest
from pydantic import BaseModel, ConfigDict

from news_agent.harness import (
    CapabilityRegistry,
    CapabilitySpec,
    ExecutionConfig,
    Executor,
    ToolCall,
)
from news_agent.harness.contracts import TransientCapabilityError


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int = 0


def context(executor):
    return executor.context(principal="service", allowed_capabilities=executor.registry.ids)


async def test_cancellation_drains_children():
    registry = CapabilityRegistry()
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def handler(args, ctx):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    registry.register(CapabilitySpec(id="wait", input_model=Args, handler=handler))
    executor = Executor(registry)
    task = asyncio.create_task(
        executor.execute(ToolCall(id="a", capability_id="wait"), context(executor))
    )
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped.is_set()


async def test_unknown_write_is_not_retried_and_following_read_is_blocked():
    registry = CapabilityRegistry()
    calls = []

    async def write(args, ctx):
        calls.append("write")
        await asyncio.Event().wait()

    async def read(args, ctx):
        calls.append("read")

    registry.register(
        CapabilitySpec(
            id="send",
            input_model=Args,
            handler=write,
            effect="delivery",
            timeout_seconds=0.01,
            max_attempts=3,
        )
    )
    registry.register(CapabilitySpec(id="read", input_model=Args, handler=read))
    executor = Executor(registry)
    results = await executor.execute_batch(
        [
            ToolCall(id="send", capability_id="send"),
            ToolCall(id="read", capability_id="read"),
        ],
        context(executor),
    )
    assert [result.status for result in results] == ["unknown_outcome", "dependency_failed"]
    assert calls == ["write"]


async def test_retry_budget_and_private_exception_messages():
    registry = CapabilityRegistry()
    calls = []

    async def retry(args, ctx):
        calls.append(1)
        raise TransientCapabilityError("temporarily unavailable")

    async def fail(args, ctx):
        raise RuntimeError("secret-token-must-not-escape")

    registry.register(CapabilitySpec(id="retry", input_model=Args, handler=retry, max_attempts=3))
    registry.register(CapabilitySpec(id="fail", input_model=Args, handler=fail))
    executor = Executor(registry, limits=ExecutionConfig(max_calls_per_run=2))
    result = await executor.execute(ToolCall(id="retry", capability_id="retry"), context(executor))
    assert result.status == "budget_exceeded"
    assert len(calls) == 2
    result = await executor.execute(ToolCall(id="fail", capability_id="fail"), context(executor))
    assert result.status == "failed"
    assert "secret" not in result.model_dump_json()
