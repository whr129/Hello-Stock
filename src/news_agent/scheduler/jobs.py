import asyncio
import logging
import signal
import sys
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from datetime import datetime
from time import monotonic
from typing import Any

from sqlalchemy.ext.asyncio import async_sessionmaker

from news_agent.graph.scheduler_graph import build_scheduler_graph
from news_agent.logging import configure_logging
from news_agent.observability.runtime import RuntimeTraceService
from news_agent.scheduler.service import run_scheduler_tick
from news_agent.settings import Settings, get_settings
from news_agent.storage.database import create_session_factory
from news_agent.v2.headlines import collect_headlines, initialize_registry

logger = logging.getLogger(__name__)
_TRACE_WRITE_SECONDS = 2.0


async def run_scheduler_once(
    session_factory: async_sessionmaker, settings: Settings, job_type: str = "manual",
    *, scheduled: bool = False,
) -> dict:
    graph = build_scheduler_graph(session_factory, settings)
    logger.info("scheduler run starting", extra={"job_type": job_type})
    result = await graph.ainvoke({
        "job_type": job_type, "errors": [],
        "metadata": {"scheduled": True} if scheduled else {},
    })
    logger.info(
        "scheduler run completed",
        extra={
            "job_type": job_type,
            "error_count": len(result.get("errors", [])),
            "summary_count": len(result.get("summaries", [])),
            "saved_article_count": result.get("metadata", {}).get("saved_article_count", 0),
        },
    )
    return result


async def _legacy_theme_cycle(factory: async_sessionmaker, settings: Settings) -> dict:
    """Recheck local settings around writes. A live handoff still needs a database fence."""
    from news_agent.v2.discovery import discover_themes

    async with factory.begin() as session:
        settings.require_legacy_theme_writer()
        mode = settings.theme_discovery_mode
        result = await discover_themes(session, mode=mode, settings=settings)
        settings.require_legacy_theme_writer()
        if mode != settings.theme_discovery_mode:
            raise ValueError("Legacy theme mode changed during discovery")
        return result


async def scheduler_loop(settings: Settings, stop: asyncio.Event | None = None) -> None:
    from news_agent.alerts.config import resolve_alert_settings

    alert_settings = resolve_alert_settings(settings)
    async with AsyncExitStack() as stack:
        factory = create_session_factory(settings)
        stack.push_async_callback(factory.kw["bind"].dispose)
        if settings.change_capture_enabled:
            await initialize_registry(factory)
        if not alert_settings.market_alerts_enabled and not settings.change_capture_enabled:
            await _bulk_scheduler_loop(settings, factory, stop)
            return
        trace = RuntimeTraceService(factory, alert_settings)
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(_bulk_scheduler_loop(settings, factory, stop), name="bulk-research")
            if settings.change_capture_enabled:
                tasks.create_task(
                    _market_periodic(
                        # Allow for jitter around the persistent 15-minute poll limit.
                        "headline_discovery", lambda: collect_headlines(factory), 905, trace, stop
                    ),
                    name="headline-discovery",
                )
                if settings.headline_review_launch_json:
                    from news_agent.v2.headline_review import review_cycle

                    tasks.create_task(
                        _market_periodic(
                            "headline_review", lambda: review_cycle(factory, settings),
                            60, trace, stop,
                        ),
                        name="headline-review",
                    )
                if settings.article_reading_launch_json:
                    from news_agent.v2.article_reading import read_cycle

                    tasks.create_task(
                        _market_periodic(
                            "article_reading", lambda: read_cycle(factory, settings),
                            60, trace, stop,
                        ),
                        name="article-reading",
                    )
                if settings.issuer_feeds_enabled:
                    tasks.create_task(
                        _market_periodic(
                            "issuer_releases", lambda: _collect_issuers(factory, stop=stop),
                            # Hourly polls cannot cover ten pages in a two-hour window.
                            300 if alert_settings.market_alerts_enabled else 900, trace, stop,
                        ),
                        name="issuer-releases",
                    )
                    # A slow press room must not delay the alert feeds.
                    tasks.create_task(
                        _market_periodic(
                            "issuer_collection",
                            lambda: _collect_issuers(factory, collection_only=True, stop=stop),
                            900, trace, stop,
                        ),
                        name="issuer-collection",
                    )
                    if settings.discovery_capture_roster:
                        from news_agent.discovery.runtime import capture_cycle

                        tasks.create_task(
                            _market_periodic(
                                "discovery_capture", lambda: capture_cycle(factory, settings),
                                300, trace, stop,
                            ),
                            name="discovery-capture",
                        )
                        if settings.discovery_approval_launch_json:
                            from news_agent.discovery.automatic_approval import approval_cycle

                            tasks.create_task(
                                _market_periodic(
                                    "discovery_approval", lambda: approval_cycle(factory, settings),
                                    300, trace, stop,
                                ),
                                name="discovery-approval",
                            )
            if settings.change_capture_enabled and settings.theme_discovery_mode != "off":
                tasks.create_task(
                    _market_periodic(
                        "theme_discovery", lambda: _legacy_theme_cycle(factory, settings),
                        3600, trace, stop,
                    ),
                    name="theme-discovery",
                )
            if not alert_settings.market_alerts_enabled:
                return
            from news_agent.alerts.collector import FastNewsCollector
            from news_agent.alerts.delivery import MarketAlertDispatcher
            from news_agent.alerts.service import MarketAlertService

            service = MarketAlertService(factory, alert_settings)
            stack.push_async_callback(service.aclose)
            alert_settings = service.settings
            collector = FastNewsCollector(factory, alert_settings)
            dispatcher = MarketAlertDispatcher(factory, alert_settings)
            tasks.create_task(
                _market_periodic(
                    "market_alert_collect", collector.collect_once,
                    alert_settings.market_alert_poll_seconds, trace, stop,
                ), name="market-alert-collect",
            )
            tasks.create_task(
                _market_periodic(
                    "market_alert_assess", service.process_once,
                    alert_settings.market_alert_dispatch_seconds, trace, stop,
                ), name="market-alert-assess",
            )
            tasks.create_task(
                _market_periodic(
                    "market_alert_deliver", dispatcher.dispatch_once,
                    alert_settings.market_alert_dispatch_seconds, trace, stop,
                ), name="market-alert-deliver",
            )


async def _collect_issuers(
    factory: async_sessionmaker, *, collection_only: bool = False,
    stop: asyncio.Event | None = None,
) -> dict[str, int]:
    from news_agent.v2.issuer_feeds import ALERT_ISSUERS, ISSUER_FEEDS, collect_issuer_feeds

    processed = failed = attempted = pending = deferred = non_releases = 0
    for ticker in ISSUER_FEEDS:
        if stop is not None and stop.is_set():
            break
        if (ticker in ALERT_ISSUERS) == collection_only:
            continue
        async with factory.begin() as session:
            result = await collect_issuer_feeds(session, tickers=[ticker], limit=3)
        counts = result[ticker]
        if counts.get("waiting"):
            continue
        attempted += 1
        processed += counts.get("observations_processed", 0)
        pending += counts.get("pending_pages", 0)
        deferred += counts.get("deferred_pages", 0)
        non_releases += counts.get("skipped", {}).get("non_release", 0)
        if (
            not counts.get("observations_processed")
            or counts.get("page_errors")
            or counts.get("missed_releases")
        ):
            failed += 1
    return {
        "sources": attempted,
        "pending_pages": pending,
        "deferred_pages": deferred,
        "non_releases": non_releases,
        "observations_processed": processed,
        "failed": failed,
    }


async def _market_periodic(
    workflow: str, operation: Callable[[], Awaitable[Any]], interval: float,
    trace: RuntimeTraceService, stop: asyncio.Event | None = None,
) -> None:
    while stop is None or not stop.is_set():
        started = monotonic()
        run_id = None
        status, summary = "cancelled", "Scheduler task cancelled"
        try:
            try:
                async with asyncio.timeout(_TRACE_WRITE_SECONDS):
                    run_id = await trace.ensure_run(workflow=workflow, trigger="scheduler")
                counts = await operation()
                failed = isinstance(counts, dict) and counts.get("failed")
                summary = str(counts)[:500]
                status = "completed_with_errors" if failed else "completed"
            except Exception as error:
                # Exceptions can carry credential-bearing URLs; record only their type.
                error_type = type(error).__name__
                logger.error(
                    "scheduler task failed workflow=%s type=%s", workflow, error_type
                )
                if run_id is not None:
                    try:
                        async with asyncio.timeout(_TRACE_WRITE_SECONDS):
                            await trace.record_error(
                                run_id=run_id, workflow=workflow, step_name=workflow,
                                error_message=error_type,
                            )
                    except Exception:
                        logger.error("scheduler error recording failed workflow=%s", workflow)
                    status, summary = "failed", error_type
            if run_id is not None:
                # Retry the trace write only. The operation may already have sent an alert.
                for timeout in (_TRACE_WRITE_SECONDS, 1):
                    try:
                        async with asyncio.timeout(timeout):
                            await trace.finish_run(run_id, status=status, summary=summary)
                        break
                    except Exception:
                        logger.warning(
                            "scheduler trace write failed workflow=%s run=%s", workflow, run_id
                        )
        except asyncio.CancelledError:
            if run_id is not None:
                try:
                    async with asyncio.timeout(1):
                        await trace.finish_run(run_id, status=status, summary=summary)
                except (Exception, asyncio.CancelledError):
                    # Cleanup is best effort; never mask or delay shutdown indefinitely.
                    pass
            raise
        await _pause(stop, max(interval - (monotonic() - started), 0.1))


async def _pause(stop: asyncio.Event | None, seconds: float) -> None:
    if stop is None:
        await asyncio.sleep(seconds)
        return
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def _bulk_scheduler_loop(
    settings: Settings, factory: async_sessionmaker, stop: asyncio.Event | None = None
) -> None:
    logger.info(
        "scheduler loop starting",
        extra={"tick_seconds": settings.scheduler_tick_seconds},
    )
    last_refresh_at: dict[str, datetime] | None = None
    while stop is None or not stop.is_set():
        try:
            last_refresh_at = await run_scheduler_tick(
                settings, last_refresh_at, session_factory=factory
            )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.error("bulk scheduler tick failed type=%s", type(error).__name__)
        logger.info(
            "scheduler sleeping",
            extra={"interval_seconds": settings.scheduler_tick_seconds},
        )
        await _pause(stop, settings.scheduler_tick_seconds)


async def _serve(settings: Settings) -> None:
    stop = asyncio.Event()
    if sys.platform != "win32":
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    await scheduler_loop(settings, stop)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    asyncio.run(_serve(settings))
