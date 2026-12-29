"""Read-only operator diagnostics. This module is not exposed through MCP or Telegram."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from news_agent.alerts.config import resolve_alert_settings
from news_agent.ingestion.polling import poll_interrupted, poll_paused, poll_time
from news_agent.settings import Settings, get_settings
from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Source
from news_agent.v2.eligibility import PILOT_FEEDS, approved_source
from news_agent.v2.models import UniverseMember, UniverseVersion
from news_agent.v2.projection import covered_issuers


def feed_health(sources: list[Source], now: datetime) -> dict[str, dict[str, int]]:
    result = {kind: {"approved": 0, "fresh": 0, "errors": 0} for kind in PILOT_FEEDS}
    for source in sources:
        kind = approved_source(source)
        if kind == "issuer_release":
            result.setdefault(kind, {"approved": 0, "fresh": 0, "errors": 0})
        if kind not in result:
            continue
        result[kind]["approved"] += 1
        if source.last_success_at and now - timedelta(hours=2) <= source.last_success_at <= now:
            result[kind]["fresh"] += 1
        if poll_interrupted(source):
            result[kind]["errors"] += 1
    return result


def source_collection_health(sources: list[Source], now: datetime) -> dict[str, int]:
    result = dict.fromkeys(
        (
            "active_sources", "current_errors", "cooldown_sources", "review_required",
            "overdue_issuer_sources", "pending_issuer_pages",
            "retained_failure_events_24h", "retained_recoveries_24h",
        ),
        0,
    )
    for source in sources:
        if not source.enabled or source.owner_user_id is not None:
            continue
        result["active_sources"] += 1
        state = source.poll_health or {}
        if poll_interrupted(source):
            result["current_errors"] += 1
            result["cooldown_sources"] += poll_paused(source, now)
            result["review_required"] += bool(state.get("review"))
        if approved_source(source) == "issuer_release":
            result["pending_issuer_pages"] += (source.config or {}).get("issuer_pending_pages", 0)
            result["overdue_issuer_sources"] += not (
                source.last_success_at
                and now - timedelta(hours=2) <= source.last_success_at <= now
            )
        for event in state.get("events", []):
            at = poll_time(event.get("at"))
            if at is not None and now - timedelta(days=1) <= at <= now:
                key = (
                    "retained_failure_events_24h" if event.get("error")
                    else "retained_recoveries_24h"
                )
                result[key] += 1
    return result


async def health_report(
    factory: async_sessionmaker,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Health cutoff requires a timezone")
    now = now.astimezone(UTC)
    params = {
        "now": now,
        "since": now - timedelta(days=1),
        "period": now.strftime("%Y-%m"),
        "long_running": now - timedelta(minutes=15),
    }
    async with factory.begin() as session:
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        await session.execute(text("SET LOCAL statement_timeout = '10s'"))

        async def row(sql: str) -> dict:
            return dict((await session.execute(text(sql), params)).mappings().one())

        active = await session.scalar(
            select(UniverseVersion).where(
                UniverseVersion.active,
                UniverseVersion.effective_at <= now,
                UniverseVersion.imported_at <= now,
                UniverseVersion.activated_at <= now,
            )
        )
        members = []
        if active:
            members = list(
                await session.scalars(
                    select(UniverseMember).where(UniverseMember.list_version == active.list_version)
                )
            )
        sources = list(
            await session.scalars(
                select(Source).where(
                    Source.enabled.is_(True),
                    Source.owner_user_id.is_(None),
                )
            )
        )
        matched = covered_issuers(sources, members, now, active.activated_at) if active else set()
        roster = {
            "active_versions": int(active is not None),
            "active_members": len(members),
            "issuer_feeds_matched": len(matched),
        }
        feeds = feed_health(sources, now)
        collection = source_collection_health(sources, now)
        discovery = await row("""
            WITH scope AS (
              SELECT jsonb_array_length(cursor->'members') AS companies,
                cursor->>'latest_feed_time' AS latest_feed_time, cursor->>'scope_id' AS scope_id
              FROM source_cursors WHERE source_identity='gdelt:discovery'
            )
            SELECT coalesce((SELECT companies FROM scope),0) AS companies,
              (SELECT latest_feed_time FROM scope) AS latest_feed_time,
              count(DISTINCT o.id) AS headlines_24h, count(DISTINCT t.symbol) AS mentioned_24h
            FROM market_observations o JOIN sources s ON s.id=o.source_id
            CROSS JOIN LATERAL jsonb_array_elements_text(o.metadata_json->'tickers') t(symbol)
            WHERE s.provider='gdelt_gal' AND s.enabled AND s.owner_user_id IS NULL
              AND o.observed_at BETWEEN :since AND :now
              AND o.metadata_json->>'scope_id'=(SELECT scope_id FROM scope)
        """)
        observations = await row("""
            SELECT count(*) AS public_live, count(*) FILTER (WHERE published_at IS NULL)
              AS missing_publication_time, count(*) FILTER (WHERE embedding IS NULL)
              AS missing_embedding, count(*) FILTER (WHERE published_at>:now) AS future_dated,
              count(*) FILTER (WHERE published_at IS NULL AND updated_at IS NOT NULL
                AND o.metadata_json->>'publication_time_precision' IS DISTINCT FROM 'date')
                AS update_only,
              count(*) FILTER (WHERE published_at IS NULL
                AND o.metadata_json->>'publication_time_precision'='date') AS date_only
            FROM market_observations o JOIN sources s ON s.id=o.source_id
            WHERE o.public AND s.enabled AND s.owner_user_id IS NULL
              AND s.provider <> 'gdelt_gal'
              AND o.observed_at BETWEEN :since AND :now
              AND o.metadata_json->>'historical_partial' IS DISTINCT FROM 'true'
        """)
        assessments = await row("""
            SELECT count(*) AS total,
              count(*) FILTER (WHERE status='completed') AS completed,
              count(*) FILTER (WHERE status='excluded') AS excluded,
              count(*) FILTER (WHERE status='failed') AS failed,
              count(*) FILTER (WHERE status='unknown') AS unknown,
              count(*) FILTER (WHERE status='assessing') AS assessing
            FROM event_assessments WHERE created_at BETWEEN :since AND :now
        """)
        budgets = {}
        for name, table, period_column in (
            ("research", "research_budgets", "period"),
            ("alerts", "market_alert_budgets", "month"),
        ):
            budgets[name] = await row(f"""
                SELECT coalesce(sum(spent_usd) FILTER (WHERE {period_column}=:period),0)
                  AS month_spent_usd, coalesce(sum(reserved_usd),0) AS outstanding_reserved_usd
                FROM {table}
            """)
        delivery = await row("""
            SELECT (SELECT count(*) FROM market_alert_deliveries WHERE status='unknown')
              AS unknown_alerts,
              (SELECT count(*) FROM runtime_runs WHERE workflow='daily_research_report'
               AND metadata->>'delivery_status'='unknown') AS unknown_reports,
              (SELECT count(*) FROM alert_feedback) AS feedback_responses
        """)
        projections = await row("""
            SELECT count(*) AS completed,
              max(cutoff) AS latest_cutoff, max(completed_at) AS latest_completed_at
            FROM projection_runs WHERE status='completed' AND cutoff<=:now AND completed_at<=:now
              AND list_version IN (SELECT list_version FROM universe_versions
                WHERE active AND activated_at<=:now AND effective_at<=:now AND imported_at<=:now)
        """)
        scheduler = await row("""
            SELECT count(*) AS runs,
              count(*) FILTER (WHERE status='failed') AS failed,
              count(*) FILTER (WHERE status='completed_with_errors') AS partial,
              count(*) FILTER (WHERE status='running' AND started_at<:long_running)
                AS running_over_15_minutes
            FROM runtime_runs WHERE trigger='scheduler' AND started_at BETWEEN :since AND :now
        """)
        scheduler_current = await row("""
            WITH latest AS (
              SELECT DISTINCT ON (workflow) workflow, status
              FROM runtime_runs WHERE trigger='scheduler'
                AND started_at BETWEEN :since AND :now AND status<>'running'
              ORDER BY workflow, started_at DESC, id DESC
            )
            SELECT count(*) FILTER (WHERE status='failed') AS failed_workflows,
              count(*) FILTER (WHERE status='completed_with_errors') AS partial_workflows,
              (SELECT count(*) FROM runtime_runs WHERE trigger='scheduler' AND status='running'
               AND started_at<:long_running) AS running_over_15_minutes
            FROM latest
        """)
        scheduler_traces = await row("""
            WITH running AS (
              SELECT r.started_at, EXISTS (
                SELECT 1 FROM runtime_runs later
                WHERE later.trigger='scheduler' AND later.workflow=r.workflow
                  AND later.started_at>r.started_at AND later.started_at<=:now
                  AND later.completed_at BETWEEN later.started_at AND :now
                  AND later.status IN ('completed','completed_with_errors','failed','cancelled')
              ) AS later_finished
              FROM runtime_runs r
              WHERE r.trigger='scheduler' AND r.status='running' AND r.started_at<=:now
            )
            SELECT count(*) FILTER (WHERE started_at<:since) AS historical_running,
              count(*) FILTER (WHERE started_at<:since AND later_finished)
                AS historical_running_with_later_finished_run,
              count(*) FILTER (WHERE started_at<:since AND NOT later_finished)
                AS historical_running_without_later_finished_run,
              count(*) FILTER (WHERE started_at>=:since AND started_at<:long_running)
                AS recent_running_over_15_minutes
            FROM running
        """)
        scheduler_traces["process_state"] = "not_checked"
        fast_polls = await row("""
            WITH polls AS (
              SELECT status, completed_at,
                (regexp_match(summary, '''sources'': ([0-9]{1,9})[,}]'))[1]::bigint AS sources,
                (regexp_match(summary, '''failed'': ([0-9]{1,9})[,}]'))[1]::bigint AS failed
              FROM runtime_runs WHERE workflow='market_alert_collect' AND trigger='scheduler'
                AND started_at BETWEEN :since AND :now
            )
            SELECT count(*) AS cycles,
              count(*) FILTER (WHERE sources>0) AS cycles_with_sources,
              count(*) FILTER (WHERE sources IS NULL OR failed IS NULL)
                AS cycles_missing_attempt_counts,
              count(*) FILTER (WHERE status='completed_with_errors') AS partial_cycles,
              coalesce(sum(sources),0) AS reported_source_attempts,
              coalesce(sum(failed),0) AS reported_source_failures,
              max(completed_at) FILTER (WHERE sources>0 AND failed=0
                AND status='completed' AND completed_at<=:now) AS last_successful_poll
            FROM polls
        """)
        themes = await row("""
            SELECT count(*) AS versions,
              count(*) FILTER (WHERE status='candidate') AS candidates,
              count(*) FILTER (WHERE status IN ('emerging','active','cooling')) AS approved
            FROM themes WHERE known_at<=:now
        """)
    alert_settings = resolve_alert_settings(settings)
    flags = {
        name: getattr(settings, name)
        for name in (
            "change_capture_enabled",
            "issuer_feeds_enabled",
            "market_price_pipeline_interval_seconds",
            "research_decisions_enabled",
            "research_monthly_budget_usd",
            "daily_research_report_enabled",
            "v2_telegram_enabled",
            "v2_reports_enabled",
            "v2_feedback_enabled",
            "theme_discovery_mode",
        )
    }
    flags["market_alerts_enabled"] = alert_settings.market_alerts_enabled
    flags["market_alert_strict_sources"] = alert_settings.market_alert_strict_sources
    gaps = []
    history_warnings = []
    issuer_feeds = feeds.get("issuer_release")
    if not issuer_feeds:
        gaps.append("company_feed_unavailable")
    elif len(matched) < len(members):
        gaps.append("company_feed_partial")
    if not members:
        gaps.append("active_roster_missing")
    if discovery["companies"]:
        stamp = discovery["latest_feed_time"]
        if not stamp or datetime.fromisoformat(stamp) < now - timedelta(hours=1):
            gaps.append("headline_discovery_stale")
    gaps.extend(
        "missing_approved_feed:" + key for key, value in feeds.items() if not value["approved"]
    )
    gaps.extend(
        "stale_feed:" + key
        for key, value in feeds.items()
        if value["approved"] and not value["fresh"]
    )
    imprecise = observations["update_only"] + observations["date_only"]
    if observations["future_dated"] or observations["missing_publication_time"] > imprecise:
        gaps.append("live_publication_time_gaps")
    if observations["missing_publication_time"]:
        history_warnings.append("publication_time_missing_24h")
    if delivery["unknown_alerts"] or delivery["unknown_reports"]:
        gaps.append("unresolved_telegram_delivery")
    latest = projections["latest_cutoff"]
    if latest is None or latest < now - timedelta(hours=26):
        gaps.append("completed_projection_missing_or_stale")
    if assessments["unknown"] or any(v["outstanding_reserved_usd"] for v in budgets.values()):
        gaps.append("assessment_reservations_require_review")
    if collection["current_errors"]:
        gaps.append("source_collection_interrupted")
    if collection["overdue_issuer_sources"]:
        gaps.append("issuer_collection_overdue")
    if (
        scheduler_current["failed_workflows"] or scheduler_current["partial_workflows"]
        or scheduler_current["running_over_15_minutes"]
    ):
        gaps.append("scheduler_errors_or_long_running_work")
    if scheduler["failed"] or scheduler["partial"]:
        history_warnings.append("scheduler_errors_24h")
    return {
        "as_of": now,
        "window_hours": 24,
        "scope": "operator_aggregates",
        "quality_evaluation": "not_checked",
        "gaps": gaps,
        "history_warnings": history_warnings,
        "flags": flags,
        "roster": roster,
        "headline_discovery": discovery,
        "feeds": feeds,
        "observations_24h": observations,
        "research_assessments_24h": assessments,
        "budgets": budgets,
        "delivery": delivery,
        "projections": projections,
        "scheduler_24h": scheduler,
        "scheduler_current": scheduler_current,
        "scheduler_trace_diagnostics": scheduler_traces,
        "collection_current": collection,
        "fast_collection_24h": fast_polls,
        "themes": themes,
    }


async def _main() -> None:
    settings = get_settings()
    factory = create_session_factory(settings)
    try:
        report = await health_report(factory, settings)
        print(json.dumps(report, default=str, indent=2, sort_keys=True))
    except Exception:
        raise SystemExit("Health query failed; inspect database access and schema") from None
    finally:
        await factory.kw["bind"].dispose()


if __name__ == "__main__":
    asyncio.run(_main())
