import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.scheduler import jobs
from news_agent.settings import Settings


@pytest.mark.parametrize("enabled,interval", [(False, 900), (True, 300)])
async def test_issuer_polling_fits_alert_window(monkeypatch, enabled, interval):
    settings = Settings(
        _env_file=None, market_alerts_enabled=enabled, change_capture_enabled=True,
        issuer_feeds_enabled=True, openai_api_key="",
    )
    engine = SimpleNamespace(dispose=AsyncMock())
    factory = SimpleNamespace(kw={"bind": engine})
    monkeypatch.setattr(jobs, "create_session_factory", lambda _: factory)
    initialize = AsyncMock()
    monkeypatch.setattr(jobs, "initialize_registry", initialize)
    monkeypatch.setattr(jobs, "_bulk_scheduler_loop", AsyncMock())
    periodic = AsyncMock()
    monkeypatch.setattr(jobs, "_market_periodic", periodic)
    await jobs.scheduler_loop(settings)
    initialize.assert_awaited_once_with(factory)
    intervals = {call.args[0]: call.args[2] for call in periodic.await_args_list}
    assert intervals["issuer_releases"] == interval
    assert intervals["issuer_collection"] == 900
    assert ("market_alert_assess" in intervals) is enabled


@pytest.mark.asyncio
async def test_slow_bulk_refresh_does_not_block_collection_decisions_or_delivery(monkeypatch):
    from news_agent.alerts import collector, delivery, service

    started = {name: asyncio.Event() for name in ('bulk', 'collect', 'assess', 'deliver')}
    never = asyncio.Event()

    async def bulk(settings, session_factory, stop):
        assert session_factory is factory
        started['bulk'].set()
        await never.wait()

    async def mark(name):
        started[name].set()
        return {}

    close = AsyncMock()
    engine = SimpleNamespace(dispose=AsyncMock())
    factory = SimpleNamespace(kw={'bind': engine})
    create_factory = Mock(return_value=factory)
    dispatcher = Mock(return_value=SimpleNamespace(dispatch_once=lambda: mark('deliver')))
    monkeypatch.setattr(jobs, '_bulk_scheduler_loop', bulk)
    monkeypatch.setattr(jobs, 'create_session_factory', create_factory)
    monkeypatch.setattr(jobs, 'RuntimeTraceService', lambda *_: SimpleNamespace(
        ensure_run=AsyncMock(return_value=1), finish_run=AsyncMock(), record_error=AsyncMock(),
    ))
    monkeypatch.setattr(collector, 'FastNewsCollector', lambda *_: SimpleNamespace(
        collect_once=lambda: mark('collect'),
    ))
    monkeypatch.setattr(service, 'MarketAlertService', lambda *_: SimpleNamespace(
        process_once=lambda: mark('assess'), aclose=close, settings=settings,
    ))
    monkeypatch.setattr(delivery, 'MarketAlertDispatcher', dispatcher)
    settings = Settings(_env_file=None, market_alerts_enabled=True, openai_api_key='')
    task = asyncio.create_task(jobs.scheduler_loop(settings))
    try:
        await asyncio.wait_for(asyncio.gather(*(event.wait() for event in started.values())), 5)
        assert not task.done()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    create_factory.assert_called_once()
    dispatcher.assert_called_once_with(factory, settings)
    close.assert_awaited_once()
    engine.dispose.assert_awaited_once()


@pytest.mark.asyncio
async def test_periodic_task_records_failure_and_keeps_running():
    succeeded = asyncio.Event()
    calls = 0

    async def operation():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ValueError('do not log remote data')
        succeeded.set()
        return {'saved': 1}

    trace = SimpleNamespace(
        ensure_run=AsyncMock(return_value=1), finish_run=AsyncMock(), record_error=AsyncMock(),
    )
    task = asyncio.create_task(jobs._market_periodic('test-alert-loop', operation, 0.01, trace))
    try:
        await asyncio.wait_for(succeeded.wait(), 5)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert calls >= 2
    assert trace.record_error.await_args.kwargs['error_message'] == 'ValueError'


@pytest.mark.asyncio
async def test_drain_finishes_current_operation_without_waiting_for_next_tick():
    stop = asyncio.Event()
    trace = AsyncMock()

    async def finish_current():
        stop.set()
        await asyncio.sleep(0)
        return {"processed": 1}

    await asyncio.wait_for(jobs._market_periodic("collect", finish_current, 600, trace, stop), 1)
    trace.finish_run.assert_awaited_once_with(
        trace.ensure_run.return_value, status="completed", summary="{'processed': 1}"
    )


@pytest.mark.parametrize("operation_failed", [True, False])
async def test_trace_failure_cannot_skip_closure_or_replay_the_operation(operation_failed):
    stop = asyncio.Event()

    async def tick():
        stop.set()
        if operation_failed:
            raise ValueError("PRIVATE_OPERATION_DETAIL")
        return {"processed": 1}

    operation = AsyncMock(side_effect=tick)
    trace = SimpleNamespace(
        ensure_run=AsyncMock(return_value=42),
        record_error=AsyncMock(side_effect=OSError("PRIVATE_DB_DETAIL")),
        finish_run=AsyncMock(side_effect=[ConnectionError("PRIVATE_DB_DETAIL"), None]),
    )
    await jobs._market_periodic("market_alert_deliver", operation, 300, trace, stop)
    operation.assert_awaited_once()
    assert trace.record_error.await_count == int(operation_failed)
    assert trace.finish_run.await_count == 2
    first, retry = trace.finish_run.await_args_list
    assert first == retry
    assert first.args == (42,)
    assert first.kwargs == (
        {"status": "failed", "summary": "ValueError"} if operation_failed
        else {"status": "completed", "summary": "{'processed': 1}"}
    )


async def test_stalled_trace_writes_cannot_block_the_next_poll(monkeypatch):
    stop = asyncio.Event()
    monkeypatch.setattr(jobs, "_TRACE_WRITE_SECONDS", 0.02)

    async def record_error(**kwargs):
        await asyncio.Event().wait()

    attempts = []

    async def finish(run_id, *, status, summary):
        attempts.append((run_id, status))
        if len(attempts) == 1:
            await asyncio.Event().wait()
        if run_id == 2:
            stop.set()

    trace = SimpleNamespace(
        ensure_run=AsyncMock(side_effect=[1, 2]), record_error=record_error, finish_run=finish,
    )
    operation = AsyncMock(side_effect=[ValueError("private"), {"processed": 1}])
    await asyncio.wait_for(jobs._market_periodic("collect", operation, 0, trace, stop), 2)
    assert attempts == [(1, "failed"), (1, "failed"), (2, "completed")]
    assert operation.await_count == 2


@pytest.mark.parametrize("cleanup", ["success", "error", "timeout", "cancelled"])
async def test_cancelled_periodic_run_attempts_bounded_trace_cleanup(cleanup):
    entered = asyncio.Event()

    async def operation():
        entered.set()
        await asyncio.Event().wait()

    async def finish(*args, **kwargs):
        if cleanup == "error":
            raise OSError("PRIVATE_DATABASE_DETAIL")
        if cleanup == "timeout":
            await asyncio.Event().wait()
        if cleanup == "cancelled":
            raise asyncio.CancelledError("PRIVATE_CANCELLATION_DETAIL")

    trace = SimpleNamespace(
        ensure_run=AsyncMock(return_value=42), finish_run=AsyncMock(side_effect=finish),
        record_error=AsyncMock(),
    )
    task = asyncio.create_task(jobs._market_periodic("collect", operation, 300, trace))
    await asyncio.wait_for(entered.wait(), 2)
    task.cancel("original cancellation")
    with pytest.raises(asyncio.CancelledError, match="original cancellation"):
        await asyncio.wait_for(task, 2)
    trace.finish_run.assert_awaited_once_with(
        42, status="cancelled", summary="Scheduler task cancelled"
    )
    trace.record_error.assert_not_awaited()


async def test_cancellation_while_recording_failure_still_closes_open_trace():
    recording = asyncio.Event()

    async def operation():
        raise ValueError("PRIVATE_REMOTE_DETAIL")

    async def record_error(**kwargs):
        recording.set()
        await asyncio.Event().wait()

    trace = SimpleNamespace(
        ensure_run=AsyncMock(return_value=42), finish_run=AsyncMock(),
        record_error=AsyncMock(side_effect=record_error),
    )
    task = asyncio.create_task(jobs._market_periodic("collect", operation, 300, trace))
    await asyncio.wait_for(recording.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 2)
    trace.finish_run.assert_awaited_once_with(
        42, status="cancelled", summary="Scheduler task cancelled"
    )
    assert trace.record_error.await_args.kwargs["error_message"] == "ValueError"
