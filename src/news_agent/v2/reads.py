"""Bounded public reads of completed research. No refresh, provider, or delivery calls."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from news_agent.storage.models import Source
from news_agent.v2.models import MarketObservation, ProjectionRun, UniverseMember

TIMELINE_RUN_LIMIT = 128

TOOLS = (
    "get_market_changes",
    "get_company_timeline",
    "get_event_evidence",
    "get_signal_history",
    "get_themes",
)


class ReadArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: int | None = Field(default=None, gt=0)
    offset: int = Field(default=0, ge=0, le=10000)
    limit: int = Field(default=20, ge=1, le=100)
    issuer_id: str | None = Field(default=None, min_length=1, max_length=128)
    ticker: str | None = Field(default=None, min_length=1, max_length=16)
    industry: str | None = Field(default=None, min_length=1, max_length=128)
    theme_id: str | None = Field(default=None, min_length=1, max_length=128)
    event_id: int | None = Field(default=None, gt=0)
    revision: int | None = Field(default=None, gt=0)
    start: datetime | None = None
    end: datetime | None = None
    newest_first: bool = False
    window: Literal["7d"] = "7d"
    score_version: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def bounds(self) -> ReadArgs:
        if self.offset and self.run_id is None:
            raise ValueError("Pagination requires the returned run_id")
        if self.issuer_id and self.ticker:
            raise ValueError("Use issuer_id or ticker")
        for value in (self.start, self.end):
            if value and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("Dates require a timezone")
        if self.start and self.end and self.start > self.end:
            raise ValueError("start must not follow end")
        return self


def _pick(value: dict, keys: str) -> dict:
    return {k: value[k] for k in keys.split() if k in value}


def _url(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 4096:
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            return None
        if parsed.username or parsed.password or any(ord(c) < 32 for c in value):
            return None
        return value
    except ValueError:
        return None


def _evidence(value: dict) -> dict:
    result = _pick(value, "id title published_at observed_at excerpt origin")
    for field, limit in (("title", 512), ("excerpt", 2000), ("origin", 255)):
        if isinstance(result.get(field), str):
            result[field] = result[field][:limit]
    result["url"] = _url(value.get("url"))
    result["link_status"] = "unverified" if result["url"] else "missing"
    return result


def _event(value: dict, *, citations: bool = True) -> dict:
    result = _pick(
        value,
        "event_id event_key revision event_type change status known_at issuer_ids materiality "
        "independent_sources assessment_status",
    )
    drivers = value.get("score_drivers")
    result["score_drivers"] = (
        _pick(drivers, "formula probabilities model prompt_version") if drivers else None
    )
    evidence = value.get("evidence", [])
    result["evidence_ids"] = [e["id"] for e in evidence]
    if citations:
        result["evidence"] = [_evidence(e) for e in evidence[:3]]
        result["evidence_truncated"] = len(evidence) > 3
    return result


def _company(value: dict) -> dict:
    return _pick(
        value, "issuer_id ticker name industry checked materiality event_ids independent_sources"
    )


def _industry(value: dict) -> dict:
    result = _pick(value, "industry eligible checked affected breadth highest_materiality")
    result["companies"] = [_company(c) for c in value.get("companies", [])[:3]]
    return result


def _theme(value: dict) -> dict:
    result = _pick(
        value, "theme_id version name status current_events prior_events growth coverage_gap"
    )
    result["inferred_exposure"] = [
        {
            **_pick(e, "issuer_id role evidence_id valid_from relationship"),
            "url": _url(e.get("url")),
        }
        for e in value.get("inferred_exposure", [])[:100]
    ]
    result["exposure_truncated"] = len(value.get("inferred_exposure", [])) > 100
    return result


def _unavailable(reason: str) -> dict:
    return {"status": "unavailable", "items": [], "coverage_gaps": [reason], "next_offset": None}


async def _permitted(session: AsyncSession, payload: dict) -> bool:
    """Fail the entire snapshot closed when any derivation loses public provenance."""
    ids: set[int] = set()
    for event in payload.get("events", []):
        evidence = event.get("evidence", [])
        if not evidence:
            return False
        ids.update(e["id"] for e in evidence)
    for theme in payload.get("themes", []):
        if theme.get("status") not in {"emerging", "active", "cooling"}:
            return False
        if "evidence_ids" not in theme:
            return False
        ids.update(theme["evidence_ids"])
        ids.update(e["evidence_id"] for e in theme.get("inferred_exposure", []))
    if len(ids) > 20000:
        return False
    if not ids:
        return True
    permitted = set(
        await session.scalars(
            select(MarketObservation.id)
            .join(Source, Source.id == MarketObservation.source_id)
            .where(
                MarketObservation.id.in_(ids),
                MarketObservation.public.is_(True),
                Source.owner_user_id.is_(None),
                Source.enabled.is_(True),
            )
        )
    )
    return ids == permitted


async def _resolve_issuer(session: AsyncSession, args: ReadArgs, run: ProjectionRun) -> str | None:
    if args.issuer_id:
        return args.issuer_id
    if not args.ticker:
        return None
    ticker = args.ticker.upper()
    rows = list(
        await session.execute(
            select(UniverseMember.issuer_id, UniverseMember.ticker, UniverseMember.aliases).where(
                UniverseMember.list_version == run.list_version,
            )
        )
    )
    matched = {row.issuer_id for row in rows if ticker == row.ticker or ticker in row.aliases}
    if len(matched) != 1:
        raise ValueError("Ticker is missing or ambiguous in this run's dated universe")
    return matched.pop()


async def read_query(
    session: AsyncSession,
    tool: str,
    args: dict | ReadArgs,
    *,
    now: datetime | None = None,
) -> dict:
    """Use a read-only transaction in each transport. Caller owns the session."""
    if tool not in TOOLS:
        raise ValueError("Unknown read tool")
    args = args if isinstance(args, ReadArgs) else ReadArgs.model_validate(args)
    now = now or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now requires a timezone")
    query = select(ProjectionRun).where(
        ProjectionRun.status == "completed",
        ProjectionRun.cutoff <= now,
        ProjectionRun.completed_at <= now,
    )
    if args.run_id:
        query = query.where(ProjectionRun.id == args.run_id)
    run = await session.scalar(
        query.order_by(ProjectionRun.cutoff.desc(), ProjectionRun.id.desc()).limit(1)
    )
    if run is None or not await _permitted(session, run.payload):
        return _unavailable("Completed public research unavailable")
    if args.end and args.end > run.cutoff:
        raise ValueError("end cannot exceed the pinned cutoff")
    end = args.end or run.cutoff
    start = args.start or end - timedelta(days=30)
    if start > end or end - start > timedelta(days=366):
        raise ValueError("Date interval must be ordered and at most 366 days")
    if args.score_version and args.score_version != run.score_version:
        return _unavailable("Scoring version is incompatible with this run")
    issuer = await _resolve_issuer(session, args, run)
    coverage = run.coverage or {}
    # Internal gap strings may contain source identities. Expose categories only.
    gaps = sorted({str(g).split(":", 1)[0] for g in coverage.get("gaps", [])})
    stale = (
        now - run.cutoff > timedelta(hours=26)
        or run.cutoff > now
        or any(g.startswith(("stale_source", "missing_approved_feed")) for g in gaps)
        or not coverage.get("last_source_success")
    )
    if stale:
        gaps.append("stale_completed_run")
    if not coverage.get("baseline_available"):
        gaps.append("baseline_unavailable")
    result = {
        "status": "ok",
        "run_id": run.id,
        "as_of": run.cutoff.isoformat(),
        "previous_run_id": getattr(run, "previous_run_id", None),
        "list_version": run.list_version,
        "score_version": run.score_version,
        "last_source_success": coverage.get("last_source_success"),
        "coverage": _pick(coverage, "eligible checked issuer_feeds_matched baseline_available"),
        "coverage_gaps": gaps,
        "stale": stale,
        "untrusted_content": True,
        "informational_only": True,
    }
    events = run.payload.get("events", [])
    selected = [e for e in events if not issuer or issuer in e.get("issuer_ids", [])]
    if tool == "get_event_evidence":
        if not args.event_id or not args.revision:
            raise ValueError("event_id and revision are required")
        matched = [
            e for e in selected if e["event_id"] == args.event_id and e["revision"] == args.revision
        ]
        if not matched:
            return _unavailable("Event revision is outside the selected public run")
        result["event"] = _event(matched[0], citations=False)
        items = [_evidence(e) for e in matched[0]["evidence"]]
    elif tool == "get_company_timeline":
        if not issuer and not args.event_id:
            raise ValueError("issuer_id, ticker or event_id is required")
        scan_start = max(start, run.cutoff - timedelta(days=366))
        if start < scan_start:
            result["coverage_gaps"].append("timeline_horizon_limit")
        histories = (
            list(
                await session.scalars(
                    select(ProjectionRun)
                    .where(
                        ProjectionRun.status == "completed",
                        ProjectionRun.cutoff >= scan_start,
                        ProjectionRun.cutoff <= end,
                        ProjectionRun.completed_at <= run.completed_at,
                    )
                    .order_by(ProjectionRun.cutoff.desc(), ProjectionRun.id.desc())
                    .limit(TIMELINE_RUN_LIMIT + 1)
                )
            )
            if end >= scan_start
            else []
        )
        if len(histories) > TIMELINE_RUN_LIMIT:
            result["coverage_gaps"].append("timeline_run_scan_limit")
        by_revision: dict[int, dict] = {}
        for prior in histories[:TIMELINE_RUN_LIMIT]:
            if prior.id != run.id and not await _permitted(session, prior.payload):
                if "public_history_unavailable" not in result["coverage_gaps"]:
                    result["coverage_gaps"].append("public_history_unavailable")
                continue
            for event in prior.payload.get("events", []):
                observed = datetime.fromisoformat(event["known_at"])
                if not scan_start <= observed <= min(end, prior.cutoff):
                    continue
                if issuer and issuer not in event.get("issuer_ids", []):
                    continue
                if args.event_id and event["event_id"] != args.event_id:
                    continue
                if event["event_id"] in by_revision:
                    continue
                item = {**_event(event), "run_id": prior.id, "score_version": prior.score_version}
                if prior.score_version != run.score_version:
                    item["coverage_gap"] = "incompatible_score_version"
                by_revision[event["event_id"]] = item
        items = sorted(
            by_revision.values(),
            key=lambda e: (
                datetime.fromisoformat(e["known_at"]),
                e["event_id"],
            ),
        )
        # Mark older revisions before slicing so a withdrawal on a newer page
        # remains visible when the reader navigates back to the original.
        latest: dict[str, dict] = {}
        for item in reversed(items):
            if key := item.get("event_key"):
                current = latest.setdefault(key, item)
                if current["revision"] > item["revision"]:
                    item["superseded_by"] = _pick(current, "event_id revision status")
        if args.newest_first:
            items.reverse()
        result["history_window"] = {
            "start": scan_start.isoformat(),
            "end": end.isoformat(),
            "runs_scanned": min(len(histories), TIMELINE_RUN_LIMIT),
        }
        result["coverage_gaps"].append("retained_completed_runs_only")
    elif tool == "get_themes":
        items = [
            _theme(t)
            for t in run.payload.get("themes", [])
            if not args.theme_id or t["theme_id"] == args.theme_id
        ]
    elif tool == "get_signal_history":
        if bool(issuer) == bool(args.theme_id):
            raise ValueError("Specify one issuer/ticker or theme_id")
        histories = list(
            await session.scalars(
                select(ProjectionRun)
                .where(
                    ProjectionRun.status == "completed",
                    ProjectionRun.cutoff >= start,
                    ProjectionRun.cutoff <= end,
                    ProjectionRun.completed_at <= run.completed_at,
                )
                .order_by(ProjectionRun.cutoff, ProjectionRun.id)
                .offset(args.offset)
                .limit(args.limit + 1)
            )
        )
        items = []
        for prior in histories[: args.limit]:
            if not await _permitted(session, prior.payload):
                items.append(
                    {"status": "unavailable", "coverage_gap": "public_history_unavailable"}
                )
                continue
            if prior.score_version != run.score_version:
                items.append(
                    {
                        "run_id": prior.id,
                        "as_of": prior.cutoff.isoformat(),
                        "coverage_gap": "incompatible_score_version",
                    }
                )
                continue
            snapshots = prior.payload.get("companies" if issuer else "themes", [])
            snapshot = next(
                (
                    s
                    for s in snapshots
                    if s.get("issuer_id" if issuer else "theme_id") == (issuer or args.theme_id)
                ),
                None,
            )
            items.append(
                {
                    "run_id": prior.id,
                    "as_of": prior.cutoff.isoformat(),
                    "snapshot": (_company(snapshot) if issuer else _theme(snapshot))
                    if snapshot
                    else None,
                    "coverage_gap": None if snapshot else "snapshot_unavailable",
                }
            )
        result.update(
            items=items,
            next_offset=args.offset + args.limit if len(histories) > args.limit else None,
        )
        return result
    else:
        items = [
            _industry(i)
            for i in run.payload.get("industries", [])
            if not args.industry or i["industry"] == args.industry
        ]
        if issuer:
            # Industries retain only the three leaders. A direct lookup must
            # select from the full company snapshot, including unranked members.
            target = next(
                (c for c in run.payload.get("companies", []) if c["issuer_id"] == issuer),
                None,
            )
            if target is None:
                result["coverage_gaps"].append("issuer_outside_universe")
                items = []
            else:
                items = [
                    {**i, "companies": [_company(target)]}
                    for i in items if i["industry"] == target["industry"]
                ]
        shown = items[args.offset : args.offset + args.limit]
        company_ids = {c["issuer_id"] for i in shown for c in i["companies"]}
        matching = [e for e in selected if company_ids.intersection(e.get("issuer_ids", []))]
        if not args.industry and not issuer and not args.offset:
            matching += [
                e
                for e in selected
                if not company_ids.intersection(e.get("issuer_ids", []))
                and (
                    e.get("status") == "withdrawn"
                    or e.get("revision", 1) > 1
                    or e.get("materiality") is not None
                )
            ]
        # A large evidence set must never push a featured company's primary
        # event beyond the page. Keep the report order first and then the remaining evidence.
        leads = {}
        for industry in shown:
            for company in industry["companies"]:
                if company.get("event_ids"):
                    leads.setdefault(company["event_ids"][0], len(leads))
        matching.sort(key=lambda event: leads.get(event["event_id"], len(leads)))
        result["events"] = [_event(e) for e in matching[:100]]
        result["events_truncated"] = len(matching) > 100
    result.update(
        items=items[args.offset : args.offset + args.limit],
        next_offset=args.offset + args.limit if len(items) > args.offset + args.limit else None,
    )
    return result


def read_session_factory(url: str) -> async_sessionmaker:
    if not url.startswith("postgresql+asyncpg://"):
        raise ValueError("V2_MCP_DATABASE_URL must use postgresql+asyncpg")
    engine = create_async_engine(
        url, pool_size=2, max_overflow=0, pool_timeout=5, connect_args={"command_timeout": 10}
    )
    return async_sessionmaker(engine, expire_on_commit=False)


async def execute_read(factory: async_sessionmaker, tool: str, args: dict) -> dict:
    async with asyncio.timeout(15):
        async with factory.begin() as session:
            await session.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            )
            return await read_query(session, tool, args)


async def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=TOOLS)
    parser.add_argument(
        "--args", default="{}", help="JSON object, include run_id to pin follow-ups"
    )
    args = parser.parse_args()
    factory = read_session_factory(os.environ["V2_MCP_DATABASE_URL"])
    try:
        print(json.dumps(await execute_read(factory, args.tool, json.loads(args.args))))
    finally:
        await factory.kw["bind"].dispose()


if __name__ == "__main__":
    asyncio.run(_main())
