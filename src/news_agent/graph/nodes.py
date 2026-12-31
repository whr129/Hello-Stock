import asyncio
import json
import logging
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from news_agent.graph.state import SchedulerState
from news_agent.ingestion.dedupe import content_hash
from news_agent.ingestion.errors import (
    ConflictingFeedEntries,
    error_code,
    http_error_status,
    retry_after,
)
from news_agent.ingestion.market_impact import MarketImpactClassifier
from news_agent.ingestion.polling import backoff, poll_paused
from news_agent.ingestion.providers import IngestProviderRegistry
from news_agent.markets.yahoo import YahooMarketDataProvider
from news_agent.memory.embeddings import EmbeddingService
from news_agent.observability.runtime import (
    RefreshReportService,
    RuntimeAlertService,
    RuntimeTraceService,
    summarize_run_state,
)
from news_agent.research.scheduler import (
    backfill_signal_evidence_links,
    count_confident_signal_context,
    enrich_market_sectors,
    extract_market_mentions,
    prune_market_research_data,
    score_market_signals,
)
from news_agent.research.source_health import score_source_health, source_is_suppressed
from news_agent.settings import Settings
from news_agent.storage.models import Article, JobRun, Source
from news_agent.storage.repositories import (
    ArticleRepository,
    EmbeddingRepository,
    JobRepository,
    MarketEntityRepository,
    MarketMentionRepository,
    MarketRepository,
    SourceRepository,
    SummaryRepository,
)
from news_agent.summarizer.service import Summarizer, SummaryRequest

logger = logging.getLogger(__name__)
DEFAULT_SOURCE_PACK_PATH = (
    Path(__file__).resolve().parents[3] / "docs" / "market-research" / "default-sources.json"
)


def scheduled_capture_only(settings: Settings | None, state: SchedulerState) -> bool:
    """Retire automatic v1 research only after both v2 switches are enabled."""
    return bool(
        getattr(settings, "v2_reports_enabled", False)
        and getattr(settings, "change_capture_enabled", False)
        and state.get("metadata", {}).get("scheduled") is True
    )


def _source_dict_to_model(payload: dict[str, Any]) -> Source:
    return Source(
        id=payload["id"],
        owner_user_id=payload.get("owner_user_id"),
        name=payload["name"],
        url=payload["url"],
        provider=payload["provider"],
        external_account=payload["external_account"],
        config=dict(payload.get("config") or {}),
        field_mapping=dict(payload.get("field_mapping") or {}),
        fetch_mode=payload.get("fetch_mode"),
        category=payload["category"],
        enabled=payload.get("enabled", True),
        trust_score=payload.get("trust_score", 0.5),
    )


class SchedulerNodes:
    def __init__(self, session_factory: async_sessionmaker, settings: Settings) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.market_provider = YahooMarketDataProvider()
        self.summarizer = Summarizer(settings)
        self.embedding_service = EmbeddingService(settings)
        self.ingest_registry = IngestProviderRegistry(settings)
        self.market_impact_classifier = MarketImpactClassifier(settings)
        self.trace_service = RuntimeTraceService(session_factory, settings)
        self.alert_service = RuntimeAlertService(session_factory, settings)
        self.report_service = RefreshReportService(session_factory)

    def traced(self, step_name: str, func):
        async def wrapped(state: SchedulerState) -> SchedulerState:
            workflow = state.get("job_type", "scheduler")
            run_id = await self.trace_service.ensure_run(
                workflow=workflow,
                trigger=workflow,
                metadata={"job_id": state.get("job_id", 0)},
                run_id=state.get("runtime_run_id"),
            )
            parent_step_id = state.get("active_step_id")
            step_id = await self.trace_service.start_step(
                run_id=run_id,
                workflow=workflow,
                step_name=step_name,
                step_type="node",
                parent_step_id=parent_step_id,
                metadata={"job_id": state.get("job_id", 0)},
            )
            state = {**state, "runtime_run_id": run_id, "active_step_id": step_id}
            try:
                result = await func(state)
            except Exception as exc:
                message = str(exc)
                if state.get("job_id"):
                    async with self.session_factory() as session:
                        job = await session.get(JobRun, state["job_id"])
                        if job is not None:
                            await JobRepository(session).finish(
                                job, status="failed", error_message=message,
                            )
                            await session.commit()
                await self.trace_service.finish_step(
                    step_id,
                    status="failed",
                    error_message=message,
                )
                error_id = await self.trace_service.record_error(
                    run_id=run_id,
                    workflow=workflow,
                    step_name=step_name,
                    error_message=message,
                    step_id=step_id,
                    metadata={"job_id": state.get("job_id", 0)},
                )
                await self.trace_service.finish_run(run_id, status="failed", summary=message[:500])
                if _is_refresh_workflow(workflow):
                    failed_state = {
                        **state,
                        "runtime_run_id": run_id,
                        "errors": [*list(state.get("errors", [])), message],
                    }
                    await self.report_service.record(
                        run_id=run_id,
                        status="failed",
                        state=failed_state,
                    )
                await self.alert_service.send_alert(
                    run_id=run_id,
                    error_id=error_id,
                    message_text=(
                        f"Runtime alert\n"
                        f"- Workflow: {workflow}\n"
                        f"- Run: {run_id}\n"
                        f"- Step: {step_name}\n"
                        f"- Error: {message}"
                    ),
                )
                raise

            result = {**result, "runtime_run_id": run_id, "active_step_id": parent_step_id}
            await self.trace_service.finish_step(step_id, status="completed")
            if step_name == "retry_or_recover":
                status = "completed_with_errors" if result.get("errors") else "completed"
                await self.trace_service.finish_run(
                    run_id,
                    status=status,
                    summary=summarize_run_state(workflow, result),
                )
                if _is_refresh_workflow(workflow):
                    await self.report_service.record(
                        run_id=run_id,
                        status=status,
                        state=result,
                    )
                if result.get("errors"):
                    await self.alert_service.send_alert(
                        run_id=run_id,
                        message_text=(
                            f"Runtime alert\n"
                            f"- Workflow: {workflow}\n"
                            f"- Run: {run_id}\n"
                            f"- Step: {step_name}\n"
                            f"- Errors: {len(result['errors'])}\n"
                            f"- First error: {result['errors'][0]}"
                        ),
                    )
            return result

        return wrapped

    async def _run_blocking_with_timeout(self, label: str, func, timeout_seconds: int):
        started_at = perf_counter()
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(func),
                timeout=timeout_seconds,
            )
        except TimeoutError as exc:
            elapsed = perf_counter() - started_at
            logger.warning(
                "scheduler timed out %s after %.2fs timeout=%ss",
                label,
                elapsed,
                timeout_seconds,
            )
            raise TimeoutError(f"{label} timed out after {timeout_seconds}s") from exc

        elapsed = perf_counter() - started_at
        logger.info("scheduler finished %s in %.2fs", label, elapsed)
        return result

    async def _run_with_retries(
        self,
        *,
        label: str,
        func,
        timeout_seconds: int,
        max_attempts: int,
        backoff_seconds: int,
        attempts: list[dict[str, Any]],
        before_attempt=None,
        source_request: bool = False,
    ):
        max_attempts = max(max_attempts, 1)
        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            started_at = perf_counter()
            try:
                if before_attempt is not None:
                    await before_attempt()
                result = await self._run_blocking_with_timeout(
                    label=f"{label} attempt={attempt}",
                    func=func,
                    timeout_seconds=timeout_seconds,
                )
            except Exception as exc:
                elapsed_ms = max(int((perf_counter() - started_at) * 1000), 0)
                last_error = exc
                detail = error_code(exc) if source_request else str(exc)
                attempts.append(
                    {
                        "attempt": attempt,
                        "status": "failed",
                        "duration_ms": elapsed_ms,
                        "error": detail,
                    }
                )
                logger.warning(
                    "scheduler provider attempt failed "
                    "label=%s attempt=%s max_attempts=%s error=%s",
                    label,
                    attempt,
                    max_attempts,
                    detail,
                )
                if source_request:
                    # Long provider waits belong to the next poll, never this worker.
                    transient = detail in {"network", "timeout", "http_408"} or detail.startswith(
                        "http_5"
                    )
                    if not transient or retry_after(exc, datetime.now(UTC)):
                        break
                if attempt < max_attempts:
                    sleep_seconds = (
                        backoff(backoff_seconds, attempt, 30)
                        if source_request else max(backoff_seconds, 0) * attempt
                    )
                    attempts[-1]["backoff_seconds"] = sleep_seconds
                    if sleep_seconds:
                        await asyncio.sleep(sleep_seconds)
                continue

            elapsed_ms = max(int((perf_counter() - started_at) * 1000), 0)
            attempts.append(
                {
                    "attempt": attempt,
                    "status": "completed",
                    "duration_ms": elapsed_ms,
                }
            )
            return result

        if last_error is not None:
            raise last_error
        raise RuntimeError(f"{label} failed without an exception")

    async def load_due_sources(self, state: SchedulerState) -> SchedulerState:
        job_type = state.get("job_type", "market_research_refresh")
        pipeline_scope = _pipeline_scope(job_type, state.get("pipeline_scope"))
        logger.info(
            "scheduler loading due work",
            extra={"job_type": job_type, "pipeline_scope": pipeline_scope},
        )
        async with self.session_factory() as session:
            source_repo = SourceRepository(session)
            default_sources = _default_sources_from_settings(self.settings)
            if default_sources:
                logger.info(
                    "scheduler ensuring configured default sources",
                    extra={"source_count": len(default_sources)},
                )
                await source_repo.ensure_default_sources(default_sources)
                await session.commit()
            sources = await source_repo.list_all_enabled()
            enabled_source_count = len(sources)
            if pipeline_scope == "market_prices":
                sources = []
            elif pipeline_scope in {"breaking_resources", "daily_resources"}:
                sources = [
                    source
                    for source in sources
                    if _source_in_pipeline(source, pipeline_scope)
                    and _source_is_due(source, self.settings)
                    and not _source_health_suppressed(source, self.settings)
                ]
            else:
                sources = [
                    source
                    for source in sources
                    if _source_is_due(source, self.settings)
                    and not _source_health_suppressed(source, self.settings)
                ]
            tickers = (
                await self._market_universe_symbols(session)
                if pipeline_scope in {"all", "market_prices"}
                else []
            )
            job = await JobRepository(session).start(job_type)
            await session.commit()

        due_sources = [
            {
                "id": source.id,
                "owner_user_id": source.owner_user_id,
                "name": source.name,
                "url": source.url,
                "provider": source.provider,
                "external_account": source.external_account,
                "config": dict(source.config or {}),
                "field_mapping": dict(source.field_mapping or {}),
                "fetch_mode": source.fetch_mode,
                "enabled": source.enabled,
                "trust_score": source.trust_score,
                "last_fetched_at": source.last_fetched_at,
                "last_success_at": source.last_success_at,
                "last_error": source.last_error,
                "category": source.category,
            }
            for source in sources
        ]
        logger.info(
            "scheduler loaded due work",
            extra={
                "job_id": job.id,
                "source_count": len(due_sources),
                "ticker_count": len(tickers),
            },
        )
        return {
            **state,
            "job_id": job.id,
            "due_sources": due_sources,
            "due_tickers": tickers,
            "errors": state.get("errors", []),
            "metadata": {
                **state.get("metadata", {}),
                "pipeline_scope": pipeline_scope,
                "fetch_metrics": {
                    "sources": {
                        "enabled": enabled_source_count,
                        "due": len(due_sources),
                        "skipped": max(enabled_source_count - len(due_sources), 0),
                    },
                    "tickers": {"due": len(tickers)},
                    "retry_count": 0,
                    "failures": [],
                },
            },
        }

    async def _market_universe_symbols(self, session) -> list[str]:
        configured = _parse_symbol_csv(self.settings.market_universe_symbols)
        entities = [
            entity.ticker
            for entity in await MarketEntityRepository(session).list_active()
            if entity.ticker
        ]
        mentioned = await MarketMentionRepository(session).top_tickers(
            since=datetime.now(UTC) - timedelta(days=7),
            limit=25,
        )
        return sorted(dict.fromkeys(configured + entities + mentioned))

    async def fetch_parallel(self, state: SchedulerState) -> SchedulerState:
        fetched_articles: list[dict[str, Any]] = []
        errors = list(state.get("errors", []))
        provider_counts: dict[str, int] = {}
        metadata = dict(state.get("metadata") or {})
        fetch_metrics = _ensure_fetch_metrics(metadata)
        source_metrics = fetch_metrics["sources"]
        ticker_metrics = fetch_metrics["tickers"]
        source_metrics["attempted"] = 0
        source_metrics["succeeded"] = 0
        source_metrics["failed"] = 0
        source_metrics["items_fetched"] = 0
        source_metrics["health"] = dict(source_metrics.get("health") or {})
        ticker_metrics["attempted"] = 0
        ticker_metrics["succeeded"] = 0
        ticker_metrics["failed"] = 0
        logger.info(
            "scheduler fetching feeds",
            extra={"source_count": len(state.get("due_sources", []))},
        )

        for source in state.get("due_sources", []):
            if getattr(self.settings, "change_capture_enabled", False):
                # The fast collector may have paused a source since the bulk queue was built.
                async with self.session_factory() as session:
                    current = await session.get(Source, source["id"])
                    if not current or not current.enabled or poll_paused(
                        current, datetime.now(UTC)
                    ):
                        continue
            provider_step_id: int | None = None
            source_metrics["attempted"] += 1
            attempts: list[dict[str, Any]] = []
            started = perf_counter()
            try:
                provider_step_id = await self.trace_service.start_step(
                    run_id=state["runtime_run_id"],
                    workflow=state.get("job_type", "scheduler"),
                    step_name=f"source:{source['name']}",
                    step_type="provider",
                    parent_step_id=state.get("active_step_id"),
                    metadata={"provider": source["provider"], "source_id": source["id"]},
                )
                logger.info(
                    "scheduler fetching feed source_id=%s timeout=%ss",
                    source["id"],
                    self.settings.rss_fetch_timeout_seconds,
                )
                provider = self.ingest_registry.get(source["provider"])
                source_payload = dict(source)
                from news_agent.ingestion.pacing import reserve_host

                pace = None
                if getattr(self.settings, "change_capture_enabled", False):
                    from functools import partial

                    pace = partial(
                        reserve_host, self.session_factory, _source_dict_to_model(source_payload)
                    )
                articles = await self._run_with_retries(
                    label=f"source id={source['id']}",
                    source_request=True,
                    before_attempt=pace,
                    attempts=attempts,
                    max_attempts=self.settings.source_fetch_max_attempts,
                    backoff_seconds=self.settings.source_fetch_retry_backoff_seconds,
                    timeout_seconds=self.settings.rss_fetch_timeout_seconds + 2,
                    func=lambda payload=source_payload, provider=provider: provider.fetch_items(
                        _source_dict_to_model(payload),
                        timeout_seconds=self.settings.rss_fetch_timeout_seconds,
                    ),
                )
                conflicts = getattr(articles, "cleaning_conflicts", 0)
                for key in ("cleaning_conflicts", "cleaning_rejected", "cleaning_duplicates"):
                    source_metrics[key] = source_metrics.get(key, 0) + getattr(articles, key, 0)
                articles = _limit_articles_for_source(source, articles, self.settings)
                articles = _exclude_items_for_source(source, articles, self.settings)
                for article in articles:
                    fetched_articles.append(
                        {
                            "source_id": source["id"],
                            "source_name": source["name"],
                            "provider": source["provider"],
                            "category": source["category"],
                            "title": article.title,
                            "url": article.url,
                            "published_at": article.published_at,
                            "summary": article.body_text,
                            "author": article.author,
                            "provider_metadata": _capture_metadata(article),
                        }
                    )
                source_metrics["items_fetched"] += len(articles)
                if conflicts:
                    # Keep unrelated entries, but leave the source coverage watermark unchanged.
                    raise ConflictingFeedEntries("Unresolved feed revisions")
                fetched_at = datetime.now(UTC)
                duration_ms = int((perf_counter() - started) * 1000)
                retry_count = max(len(attempts) - 1, 0)
                fetch_metrics["retry_count"] += retry_count
                source_metrics["succeeded"] += 1
                source_metrics["health"][source["name"]] = "empty" if not articles else "healthy"
                provider_counts[source["provider"]] = provider_counts.get(
                    source["provider"],
                    0,
                ) + len(articles)
                await self.trace_service.finish_step(
                    provider_step_id,
                    status="completed",
                    metadata={
                        "article_count": len(articles),
                        "attempts": attempts,
                        "retry_count": retry_count,
                    },
                )
                logger.info(
                    "scheduler fetched source source=%s articles=%s",
                    source["name"],
                    len(articles),
                )
                if getattr(self.settings, "change_capture_enabled", False):
                    metadata.setdefault("capture_successes", []).append(
                        (source["id"], fetched_at.isoformat(), duration_ms)
                    )
                else:
                    async with self.session_factory() as session:
                        await SourceRepository(session).mark_fetch_result(
                            source["id"], fetched_at=fetched_at, success=True,
                            duration_ms=duration_ms,
                        )
                        await session.commit()
            except Exception as exc:
                failure_time = datetime.now(UTC)
                detail = error_code(exc)
                retry_count = max(len(attempts) - 1, 0)
                fetch_metrics["retry_count"] += retry_count
                source_metrics["failed"] += 1
                failure = {
                    "kind": "source",
                    "name": source["name"],
                    "provider": source["provider"],
                    "attempt_count": len(attempts),
                    "error": detail,
                }
                fetch_metrics["failures"].append(failure)
                source_metrics["health"][source["name"]] = "failing"
                if provider_step_id is not None:
                    await self.trace_service.finish_step(
                        provider_step_id,
                        status="failed",
                        error_message=detail,
                        metadata={"attempts": attempts, "retry_count": retry_count},
                    )
                    await self.trace_service.record_error(
                        run_id=state["runtime_run_id"],
                        workflow=state.get("job_type", "scheduler"),
                        step_name=f"source:{source['name']}",
                        error_message=detail,
                        step_id=provider_step_id,
                        metadata={"provider": source["provider"], "source_id": source["id"]},
                    )
                logger.warning(
                    "scheduler source fetch failed source_id=%s error=%s",
                    source["id"],
                    detail,
                )
                errors.append(f"source {source['id']}: {detail}")
                async with self.session_factory() as session:
                    await SourceRepository(session).mark_fetch_result(
                        source["id"],
                        fetched_at=failure_time,
                        success=False,
                        error=detail,
                        duration_ms=int((perf_counter() - started) * 1000),
                        retry_at=retry_after(exc, failure_time),
                        http_status=http_error_status(exc),
                        disable_unauthorized=self.settings.source_disable_unauthorized,
                    )
                    await session.commit()

        market_snapshots: list[dict[str, Any]] = []
        # Full refresh still uses these symbols for article tagging.
        scope = _pipeline_scope(state.get("job_type", ""), state.get("pipeline_scope"))
        price_symbols = state.get("due_tickers", []) if scope == "market_prices" else []
        logger.info(
            "scheduler fetching market snapshots",
            extra={"ticker_count": len(price_symbols)},
        )
        for ticker in price_symbols:
            provider_step_id = None
            ticker_metrics["attempted"] += 1
            attempts = []
            try:
                provider_step_id = await self.trace_service.start_step(
                    run_id=state["runtime_run_id"],
                    workflow=state.get("job_type", "scheduler"),
                    step_name=f"ticker:{ticker}",
                    step_type="provider",
                    parent_step_id=state.get("active_step_id"),
                    metadata={"ticker": ticker},
                )
                logger.info(
                    "scheduler fetching ticker ticker=%s timeout=%ss",
                    ticker,
                    self.settings.market_fetch_timeout_seconds,
                )
                ticker_symbol = ticker
                snapshot = await self._run_with_retries(
                    label=f"ticker ticker={ticker}",
                    attempts=attempts,
                    max_attempts=self.settings.market_fetch_max_attempts,
                    backoff_seconds=self.settings.market_fetch_retry_backoff_seconds,
                    timeout_seconds=self.settings.market_fetch_timeout_seconds,
                    func=lambda symbol=ticker_symbol: self.market_provider.get_snapshot(symbol),
                )
                retry_count = max(len(attempts) - 1, 0)
                fetch_metrics["retry_count"] += retry_count
                ticker_metrics["succeeded"] += 1
                market_snapshots.append(
                    {
                        "symbol": snapshot.symbol,
                        "price": snapshot.price,
                        "percent_change": snapshot.percent_change,
                        "indicators": snapshot.indicators,
                    }
                )
                await self.trace_service.finish_step(
                    provider_step_id,
                    status="completed",
                    metadata={
                        "symbol": snapshot.symbol,
                        "attempts": attempts,
                        "retry_count": retry_count,
                    },
                )
                logger.info(
                    "scheduler fetched ticker ticker=%s price=%s percent_change=%s",
                    snapshot.symbol,
                    snapshot.price,
                    snapshot.percent_change,
                )
            except Exception as exc:
                retry_count = max(len(attempts) - 1, 0)
                fetch_metrics["retry_count"] += retry_count
                ticker_metrics["failed"] += 1
                failure = {
                    "kind": "ticker",
                    "name": ticker,
                    "attempt_count": len(attempts),
                    "error": str(exc),
                }
                fetch_metrics["failures"].append(failure)
                if provider_step_id is not None:
                    await self.trace_service.finish_step(
                        provider_step_id,
                        status="failed",
                        error_message=str(exc),
                        metadata={"attempts": attempts, "retry_count": retry_count},
                    )
                    await self.trace_service.record_error(
                        run_id=state["runtime_run_id"],
                        workflow=state.get("job_type", "scheduler"),
                        step_name=f"ticker:{ticker}",
                        error_message=str(exc),
                        step_id=provider_step_id,
                        metadata={"ticker": ticker},
                    )
                logger.warning(
                    "scheduler ticker fetch failed ticker=%s error=%s",
                    ticker,
                    exc,
                )
                errors.append(f"{ticker}: {exc}")

        logger.info(
            "scheduler finished external fetch",
            extra={
                "article_count": len(fetched_articles),
                "market_snapshot_count": len(market_snapshots),
                "error_count": len(errors),
            },
        )
        return {
            **state,
            "fetched_articles": fetched_articles,
            "market_snapshots": market_snapshots,
            "errors": errors,
            "metadata": {
                **metadata,
                "fetch_metrics": fetch_metrics,
                "provider_counts": provider_counts,
            },
        }

    async def normalize_dedupe(self, state: SchedulerState) -> SchedulerState:
        logger.info(
            "scheduler normalizing fetched data",
            extra={
                "fetched_article_count": len(state.get("fetched_articles", [])),
                "market_snapshot_count": len(state.get("market_snapshots", [])),
            },
        )
        saved_articles: list[dict[str, Any]] = []
        due_tickers = {ticker.upper() for ticker in state.get("due_tickers", [])}
        accepted_article_count = 0
        rejected_article_count = 0
        duplicate_article_count = 0
        source_quality: dict[str, dict[str, int]] = {}
        source_quality_by_id: dict[int, dict[str, int]] = {}
        classification_metadata: list[dict[str, Any]] = []
        discovery_counts: dict[int, int] = {}
        story_batch = []

        async with self.session_factory() as session:
            article_repo = ArticleRepository(session)
            market_repo = MarketRepository(session)
            source_repo = SourceRepository(session)
            successes = sorted(state.get("metadata", {}).get("capture_successes", []))
            # Lock sources before articles, as the fast collector does. A failed capture
            # rolls back these updates and the article writes together.
            for source_id, stamp, elapsed in successes:
                await source_repo.mark_fetch_result(
                    source_id, fetched_at=datetime.fromisoformat(stamp), success=True,
                    duration_ms=elapsed,
                )

            for item in state.get("fetched_articles", []):
                title = item["title"]
                text = item.get("summary") or ""
                source_name = item.get("source_name") or "unknown"
                quality = source_quality.setdefault(
                    source_name,
                    {"fetched": 0, "accepted": 0, "rejected": 0, "saved": 0, "duplicates": 0},
                )
                quality_by_id = source_quality_by_id.setdefault(
                    int(item["source_id"]),
                    {"fetched": 0, "accepted": 0, "rejected": 0, "saved": 0, "duplicates": 0},
                )
                quality["fetched"] += 1
                quality_by_id["fetched"] += 1
                if scheduled_capture_only(getattr(self, "settings", None), state):
                    classification = self.market_impact_classifier.classify_deterministic(
                        title=title, text=text, category=item.get("category", ""),
                    )
                else:
                    classification = await self.market_impact_classifier.classify(
                        title=title,
                        text=text,
                        category=item.get("category", ""),
                        source=item.get("source_name", ""),
                        provider=item.get("provider", ""),
                    )
                classification_metadata.append(
                    {
                        "title": title[:160],
                        "url": item.get("url"),
                        **classification.metadata(),
                    }
                )
                if not classification.accepted:
                    if getattr(getattr(self, "settings", None), "change_capture_enabled", False):
                        from news_agent.v2.capture import capture_uncertain

                        await capture_uncertain(
                            session, await session.get(Source, item["source_id"]),
                            decision=classification, settings=self.settings,
                            counts=discovery_counts, story_batch=story_batch,
                            url=item["url"], title=title, text=text,
                            published_at=item.get("published_at"),
                            metadata=dict(item.get("provider_metadata") or {}),
                        )
                    rejected_article_count += 1
                    quality["rejected"] += 1
                    quality_by_id["rejected"] += 1
                    continue
                accepted_article_count += 1
                quality["accepted"] += 1
                quality_by_id["accepted"] += 1
                related_tickers = _related_tickers_for_title(title, due_tickers)
                article, created = await article_repo.upsert_article(
                    source_id=item["source_id"],
                    url=item["url"],
                    title=title,
                    published_at=item["published_at"],
                    content_hash=content_hash(title, item.get("summary"), item["url"]),
                    category=item["category"],
                    extracted_text=text,
                    author=item.get("author"),
                    related_tickers=related_tickers,
                    provider_metadata=dict(item.get("provider_metadata") or {}),
                )
                if getattr(getattr(self, "settings", None), "change_capture_enabled", False):
                    from news_agent.v2.capture import capture_article

                    source = await session.get(Source, item["source_id"])
                    if source is not None:
                        await capture_article(session, article, source, story_batch=story_batch)
                if created:
                    quality["saved"] += 1
                    quality_by_id["saved"] += 1
                    saved_articles.append(
                        {
                            "id": article.id,
                            "title": article.title,
                            "source": item["source_name"],
                            "text": article.extracted_text or article.title,
                        }
                    )
                else:
                    duplicate_article_count += 1
                    quality["duplicates"] += 1
                    quality_by_id["duplicates"] += 1

            for snapshot in state.get("market_snapshots", []):
                await market_repo.save_snapshot(
                    symbol=snapshot["symbol"],
                    price=snapshot["price"],
                    percent_change=snapshot["percent_change"],
                    indicators=snapshot["indicators"],
                )

            story_counts = {}
            if story_batch:
                from news_agent.v2.discovery import group_captured

                story_counts = await group_captured(session, story_batch)
            if successes:
                from news_agent.v2.capture import mark_captured

                for source_id, _, _ in successes:
                    await mark_captured(session, source_id)
            for source_id, quality in source_quality_by_id.items():
                await source_repo.record_source_quality(source_id, **quality)
                source = await source_repo.get_by_id(source_id)
                if source is not None:
                    health = score_source_health(
                        config=dict(source.config or {}),
                        last_success_at=source.last_success_at,
                        last_fetched_at=source.last_fetched_at,
                        last_error=source.last_error,
                    )
                    config = dict(source.config or {})
                    metrics = dict(config.get("source_health") or {})
                    metrics.update(health.as_dict())
                    config["source_health"] = metrics
                    source.config = config

            await session.commit()

        metadata = dict(state.get("metadata", {}))
        fetch_metrics = _ensure_fetch_metrics(metadata)
        source_health = fetch_metrics["sources"].setdefault("health", {})
        for source_name, quality in source_quality.items():
            if source_health.get(source_name) == "failing":
                continue
            if quality["fetched"] > 0 and quality["accepted"] == 0:
                source_health[source_name] = "low_signal"
            elif quality["fetched"] > 0 and quality["saved"] == 0 and quality["duplicates"] > 0:
                source_health[source_name] = "low_signal"
        metadata = {
            **state.get("metadata", {}),
            "fetch_metrics": fetch_metrics,
            "saved_article_count": len(saved_articles),
            "accepted_article_count": accepted_article_count,
            "rejected_article_count": rejected_article_count,
            "duplicate_article_count": duplicate_article_count,
            "source_quality": source_quality,
            "story_copies": story_counts,
            "market_impact_classifications": classification_metadata[:50],
            "market_snapshot_count": len(state.get("market_snapshots", [])),
        }
        logger.info(
            "scheduler persisted fetched data",
            extra={
                "saved_article_count": len(saved_articles),
                "market_snapshot_count": len(state.get("market_snapshots", [])),
            },
        )
        return {**state, "saved_articles": saved_articles, "metadata": metadata}

    async def embed_store(self, state: SchedulerState) -> SchedulerState:
        pipeline_scope = _pipeline_scope(state.get("job_type", ""), state.get("pipeline_scope"))
        if pipeline_scope == "market_prices":
            logger.info("scheduler skipping embeddings for market price pipeline")
            return {**state, "summaries": state.get("summaries", [])}

        async with self.session_factory() as session:
            backlog = await ArticleRepository(session).list_without_embeddings(limit=20)
            article_ids = dict.fromkeys(
                [item["id"] for item in state.get("saved_articles", [])]
                + [item.id for item in backlog]
            )
        for article_id in article_ids:
            async with self.session_factory() as session:
                article = await session.get(Article, article_id)
                if article is None:
                    continue
                expected_revision = article.revision
                text = f"{article.title}\n{article.extracted_text or ''}"
            capture = getattr(self.settings, "change_capture_enabled", False)
            embedding = await asyncio.wait_for(
                self.embedding_service.embed_text(text, exact_dimension=True)
                if capture else self.embedding_service.embed_text(text),
                timeout=self.settings.llm_timeout_seconds,
            )
            if capture:
                from news_agent.v2.discovery import attach_embedding, valid_embedding

                if not valid_embedding(embedding):
                    continue
            async with self.session_factory() as session:
                await EmbeddingRepository(session).save_article_embedding(
                    article_id=article_id, embedding=embedding,
                    embedding_model=self.settings.embedding_model,
                    expected_article_revision=expected_revision,
                )
                if capture:
                    await attach_embedding(session, article_id=article_id,
                                           revision=expected_revision, embedding=embedding,
                                           model=self.settings.embedding_model)
                await session.commit()
        return state

    async def precompute_summaries(self, state: SchedulerState) -> SchedulerState:
        pipeline_scope = _pipeline_scope(state.get("job_type", ""), state.get("pipeline_scope"))
        if pipeline_scope == "market_prices":
            return {**state, "summaries": []}
        async with self.session_factory() as session:
            articles = await ArticleRepository(session).list_without_summaries(limit=20)
        summaries: list[str] = []
        for article in articles:
            expected_revision = getattr(article, "revision", 1)
            summary_text = await asyncio.wait_for(
                self.summarizer.summarize_article(SummaryRequest(
                    title=article.title, text=article.extracted_text or article.title,
                    source=str(article.source_id or "unknown"),
                )), timeout=self.settings.llm_timeout_seconds,
            )
            embedding = await asyncio.wait_for(
                self.embedding_service.embed_text(summary_text),
                timeout=self.settings.llm_timeout_seconds,
            )
            async with self.session_factory() as session:
                revision = (await session.execute(
                    select(Article.revision).where(Article.id == article.id).with_for_update()
                )).scalar_one_or_none()
                if revision != expected_revision:
                    continue
                summary = await SummaryRepository(session).save_article_summary(
                    article_id=article.id, article_revision=expected_revision,
                    text=summary_text, model_name=self.settings.openai_model,
                )
                await EmbeddingRepository(session).save_summary_embedding(
                    summary.id, embedding, self.settings.embedding_model,
                    expected_article_revision=expected_revision,
                )
                await session.commit()
                summaries.append(summary_text)
        return {**state, "summaries": summaries}

    async def extract_mentions(self, state: SchedulerState) -> SchedulerState:
        pipeline_scope = _pipeline_scope(state.get("job_type", ""), state.get("pipeline_scope"))
        if pipeline_scope == "market_prices":
            return state

        async with self.session_factory() as session:
            count = await extract_market_mentions(session, self.settings, limit=100)
            await session.commit()
        metadata = {**state.get("metadata", {}), "mention_count": count}
        return {**state, "metadata": metadata}

    async def sector_enrichment(self, state: SchedulerState) -> SchedulerState:
        pipeline_scope = _pipeline_scope(state.get("job_type", ""), state.get("pipeline_scope"))
        if pipeline_scope == "market_prices":
            return state

        async with self.session_factory() as session:
            count = await enrich_market_sectors(session, self.settings)
        metadata = {**state.get("metadata", {}), "sector_context_count": count}
        return {**state, "metadata": metadata}

    async def evidence_backfill(self, state: SchedulerState) -> SchedulerState:
        pipeline_scope = _pipeline_scope(state.get("job_type", ""), state.get("pipeline_scope"))
        if pipeline_scope == "market_prices":
            return state

        async with self.session_factory() as session:
            count = await backfill_signal_evidence_links(session)
            await session.commit()
        metadata = {**state.get("metadata", {}), "signal_evidence_backfill_count": count}
        return {**state, "metadata": metadata}

    async def score_signals(self, state: SchedulerState) -> SchedulerState:
        pipeline_scope = _pipeline_scope(state.get("job_type", ""), state.get("pipeline_scope"))
        if pipeline_scope == "market_prices":
            return state

        async with self.session_factory() as session:
            count = await score_market_signals(session, self.settings)
            await session.commit()
        metadata = {**state.get("metadata", {}), "signal_count": count}
        return {**state, "metadata": metadata}

    async def confidence_filter(self, state: SchedulerState) -> SchedulerState:
        pipeline_scope = _pipeline_scope(state.get("job_type", ""), state.get("pipeline_scope"))
        if pipeline_scope == "market_prices":
            return state

        async with self.session_factory() as session:
            count = await count_confident_signal_context(session, self.settings)
        metadata = {**state.get("metadata", {}), "confident_signal_count": count}
        return {**state, "metadata": metadata}

    async def cleanup_market_research(self, state: SchedulerState) -> SchedulerState:
        async with self.session_factory() as session:
            count = await prune_market_research_data(session, self.settings)
            await session.commit()
        metadata = {**state.get("metadata", {}), "market_research_pruned_count": count}
        return {**state, "metadata": metadata}

    async def retry_or_recover(self, state: SchedulerState) -> SchedulerState:
        job_id = state.get("job_id")
        if not job_id:
            logger.warning("scheduler missing job_id during completion")
            return state

        async with self.session_factory() as session:
            job_repo = JobRepository(session)
            job = await session.get(JobRun, job_id)
            if job:
                errors = state.get("errors", [])
                await job_repo.finish(
                    job,
                    status="completed_with_errors" if errors else "completed",
                    error_message="\n".join(errors) if errors else None,
                )
                await session.commit()
                logger.info(
                    "scheduler job finished",
                    extra={
                        "job_id": job_id,
                        "status": "completed_with_errors" if errors else "completed",
                        "error_count": len(errors),
                    },
                )
        return state


def _parse_symbol_csv(value: str) -> list[str]:
    return [
        item.strip().upper()
        for item in value.split(",")
        if item.strip() and re.fullmatch(r"[A-Za-z][A-Za-z0-9.-]{0,14}", item.strip())
    ]


def _source_is_due(source: Source, settings: Settings, now: datetime | None = None) -> bool:
    if getattr(source, "provider", None) in {"issuer_rss", "gdelt_gal"}:
        return False  # Dedicated V2 collectors own these feeds.
    now = now or datetime.now(UTC)
    if poll_paused(source, now):
        return False
    if source.last_fetched_at is None:
        return True
    last_fetched_at = source.last_fetched_at
    if last_fetched_at.tzinfo is None:
        last_fetched_at = last_fetched_at.replace(tzinfo=UTC)
    interval = _config_int(
        dict(source.config or {}),
        "fetch_interval_seconds",
        settings.source_default_fetch_interval_seconds,
    )
    return (now - last_fetched_at).total_seconds() >= max(interval, 0)


def _source_health_suppressed(source: Source, settings: Settings) -> bool:
    if (getattr(source, "poll_health", None) or {}).get("error"):
        # Once the cooldown expires, a low historical score must not block a recovery probe.
        return False
    return source_is_suppressed(
        config=dict(source.config or {}),
        last_success_at=source.last_success_at,
        last_fetched_at=source.last_fetched_at,
        last_error=source.last_error,
        minimum_score=settings.source_health_min_score,
    )


def _pipeline_scope(job_type: str, explicit_scope: object = None) -> str:
    if isinstance(explicit_scope, str) and explicit_scope.strip():
        return explicit_scope.strip()
    if job_type in {"market_prices", "breaking_resources", "daily_resources"}:
        return job_type
    return "all"


def _source_in_pipeline(source: Source, pipeline_scope: str) -> bool:
    config = dict(source.config or {})
    raw_tier = config.get("pipeline_tier") or config.get("pipeline_tiers")
    if raw_tier is None:
        return pipeline_scope == "breaking_resources"
    if isinstance(raw_tier, list):
        tiers = {str(item).strip().lower() for item in raw_tier if str(item).strip()}
    else:
        tiers = {item.strip().lower() for item in str(raw_tier).split(",") if item.strip()}
    aliases = {
        "breaking_resources": {"breaking", "breaking_resources", "important"},
        "daily_resources": {"daily", "daily_resources", "general"},
    }
    return bool(tiers & aliases.get(pipeline_scope, {pipeline_scope}))


def _limit_articles_for_source(source: dict[str, Any], articles: list, settings: Settings) -> list:
    config = dict(source.get("config") or {})
    max_items = _config_int(config, "max_items", settings.source_max_items_per_fetch)
    max_age_hours = _config_int(config, "max_item_age_hours", settings.source_max_item_age_hours)
    cutoff = datetime.now(UTC) - timedelta(hours=max_age_hours)
    filtered = [
        article
        for article in articles
        if article.published_at is None or _aware_datetime(article.published_at) >= cutoff
    ]
    return filtered[: max(max_items, 0)]


def _exclude_items_for_source(source: dict[str, Any], articles: list, settings: Settings) -> list:
    config = dict(source.get("config") or {})
    excluded_names = _excluded_source_names(config, settings)
    if not excluded_names:
        return articles
    return [
        article
        for article in articles
        if not _article_matches_excluded_name(article, excluded_names)
    ]


def _excluded_source_names(config: dict[str, Any], settings: Settings) -> set[str]:
    values: list[str] = []
    raw_config = config.get("excluded_sources") or config.get("exclude_sources")
    if isinstance(raw_config, list):
        values.extend(str(item) for item in raw_config)
    elif isinstance(raw_config, str):
        values.extend(raw_config.split(","))
    values.extend(settings.source_excluded_names.split(","))
    return {value.strip().lower() for value in values if value.strip()}


def _article_matches_excluded_name(article, excluded_names: set[str]) -> bool:
    haystack = [
        getattr(article, "author", None),
        getattr(article, "account", None),
        getattr(article, "provider", None),
        getattr(article, "title", None),
    ]
    metadata = getattr(article, "metadata", {}) or {}
    if isinstance(metadata, dict):
        haystack.extend(str(value) for value in metadata.values() if value is not None)
    text = " ".join(str(value) for value in haystack if value).lower()
    return any(name in text for name in excluded_names)


def _config_int(config: dict[str, Any], key: str, default: int) -> int:
    try:
        return int(config.get(key, default))
    except (TypeError, ValueError):
        return default


def _default_sources_from_settings(settings: Settings) -> list[dict[str, object]]:
    raw = settings.default_sources_json.strip()
    if not raw:
        if not settings.default_source_pack_enabled:
            return []
        try:
            raw = DEFAULT_SOURCE_PACK_PATH.read_text()
        except OSError:
            logger.warning("default source pack could not be read")
            return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("invalid DEFAULT_SOURCES_JSON; no default sources will be created")
        return []
    if not isinstance(parsed, list):
        logger.warning("DEFAULT_SOURCES_JSON must be a JSON array")
        return []
    return [
        item
        for item in parsed
        if isinstance(item, dict) and _source_has_required_credentials(item, settings)
    ]


def _source_has_required_credentials(item: dict[str, object], settings: Settings) -> bool:
    provider = str(item.get("provider") or "").strip().lower()
    raw_config = item.get("config") or {}
    if not isinstance(raw_config, (Mapping, Iterable)):
        raise TypeError("default source config must be a mapping or iterable of pairs")
    config = dict(raw_config)
    if provider == "alpha_vantage":
        return bool(config.get("api_key") or settings.alpha_vantage_api_key)
    if provider == "finnhub":
        return bool(config.get("api_key") or settings.finnhub_api_key)
    if provider == "polygon":
        return bool(config.get("api_key") or settings.polygon_api_key)
    return True


def _aware_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _related_tickers_for_title(title: str, due_tickers: set[str]) -> list[str]:
    matches: list[str] = []
    for ticker in sorted(due_tickers):
        if len(ticker) == 1:
            if re.search(rf"\${re.escape(ticker)}(?:\b|$)", title, flags=re.IGNORECASE):
                matches.append(ticker)
            continue
        if re.search(rf"(?<![A-Za-z0-9$]){re.escape(ticker)}(?![A-Za-z0-9])", title):
            matches.append(ticker)
    return matches


def _is_refresh_workflow(workflow: str) -> bool:
    return workflow in {
        "market_research_refresh",
        "manual_refresh",
        "news_refresh",
        "scheduler",
        "market_prices",
        "breaking_resources",
        "daily_resources",
    }


def _ensure_fetch_metrics(metadata: dict[str, Any]) -> dict[str, Any]:
    metrics = dict(metadata.get("fetch_metrics") or {})
    sources = dict(metrics.get("sources") or {})
    tickers = dict(metrics.get("tickers") or {})
    metrics["sources"] = sources
    metrics["tickers"] = tickers
    metrics["retry_count"] = int(metrics.get("retry_count", 0) or 0)
    metrics["failures"] = list(metrics.get("failures") or [])
    return metrics


def _capture_metadata(item):
    from news_agent.v2.capture import item_metadata

    return item_metadata(item)
