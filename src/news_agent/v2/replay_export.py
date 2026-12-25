"""Export permitted completed snapshots for bounded, offline historical evaluation."""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from news_agent.storage.database import create_session_factory
from news_agent.v2.models import ProjectionRun, UniverseVersion
from news_agent.v2.ranking import REPORT_COMPANIES, REPORT_INDUSTRIES
from news_agent.v2.reads import _evidence, _permitted
from news_agent.v2.replay import MAX_FILE_BYTES, _validate, load_dataset, timestamp


def merge_companion(data: dict, companion: dict) -> None:
    allowed = {"sessions", "prices", "labels", "attention", "benchmark_issuer_id"}
    if set(companion) - allowed:
        raise ValueError("Companion may supply only outcomes, independent labels and attention")
    data.update(companion)


def add_events(data: dict, run, events: dict, assessments: dict) -> list[dict]:
    references = []
    for item in run.payload.get("events", []):
        identity = (item["event_key"], item["revision"])
        gap = {"run_id": run.id, "event_key": identity[0], "revision": identity[1]}
        if type(item.get("review_eligible")) is not bool:
            data["export_gaps"].append(gap | {"reason": "missing_recorded_eligibility"})
            continue
        evidence = item.get("evidence", [])
        try:
            published = max(timestamp(e["published_at"]) for e in evidence)
            observed = max(timestamp(e["observed_at"]) for e in evidence)
            known = timestamp(item["known_at"])
            if max(published, observed, known) > run.cutoff:
                raise ValueError("Evidence after cutoff")
        except (AttributeError, KeyError, TypeError, ValueError):
            data["export_gaps"].append(gap | {"reason": "missing_or_future_evidence_time"})
            continue
        event = {
            "event_key": identity[0],
            "revision": identity[1],
            "known_at": known.isoformat(),
            "published_at": published.isoformat(),
            "observed_at": observed.isoformat(),
            "status": item["status"],
            "event_id": item.get("event_id"),
            "event_type": item.get("event_type"),
            "independent_sources": item.get("independent_sources", 0),
            "public": True,
            "review_eligible": item["review_eligible"],
            "issuer_ids": item["issuer_ids"],
            "evidence": [_evidence(e) for e in evidence],
        }
        if identity in events and events[identity] != (
            event | {"review_eligible": events[identity]["review_eligible"]}
        ):
            data["export_gaps"].append(gap | {"reason": "revision_snapshot_changed"})
            continue
        events.setdefault(identity, event)
        reference = {
            "event_key": identity[0],
            "revision": identity[1],
            "review_eligible": item["review_eligible"],
            "eligible_issuer_ids": item.get("eligible_issuer_ids", item["issuer_ids"]),
            "issuer_support": item.get("issuer_support", {}),
            "assessed_at": None,
            "assessment_id": None,
        }
        references.append(reference)
        if item.get("materiality") is None:
            continue
        try:
            assessed = timestamp(item["assessment_known_at"])
            if assessed > run.cutoff or assessed < known:
                raise ValueError("Assessment outside event window")
        except (AttributeError, KeyError, TypeError, ValueError):
            data["export_gaps"].append(gap | {"reason": "missing_assessment_metadata"})
            continue
        assessment_key = (*identity, assessed.isoformat(), item.get("assessment_id"))
        assessment = {
            "event_key": identity[0],
            "revision": identity[1],
            "probabilities": (item.get("score_drivers") or {}).get("probabilities"),
            "assessment_id": item.get("assessment_id"),
            "assessed_at": assessed.isoformat(),
            "materiality": item["materiality"],
            "status": item.get("assessment_status", "unavailable"),
            "cost_usd": item.get("assessment_cost_usd"),
        }
        if assessment_key in assessments and assessments[assessment_key] != assessment:
            data["export_gaps"].append(gap | {"reason": "assessment_snapshot_changed"})
            continue
        assessments.setdefault(assessment_key, assessment)
        reference.update(assessed_at=assessed.isoformat(), assessment_id=item.get("assessment_id"))
    return references


async def export_replay(factory, *, start: datetime, end: datetime, companion=None) -> dict:
    if any(t.tzinfo is None or t.utcoffset() is None for t in (start, end)):
        raise ValueError("Export timestamps require timezones")
    if start > end or end > datetime.now(UTC):
        raise ValueError("Export requires a past ordered interval")
    data = {
        k: []
        for k in (
            "cutoffs",
            "rosters",
            "events",
            "assessments",
            "attention",
            "sessions",
            "prices",
            "labels",
        )
    }
    data["export_gaps"] = []
    data["snapshots"] = []
    events, assessments, rosters = {}, {}, {}
    async with factory.begin() as session:
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        runs = list(
            await session.scalars(
                select(ProjectionRun)
                .where(
                    ProjectionRun.status == "completed",
                    ProjectionRun.completed_at.is_not(None),
                    ProjectionRun.completed_at <= datetime.now(UTC),
                    ProjectionRun.cutoff >= start,
                    ProjectionRun.cutoff <= end,
                )
                .order_by(ProjectionRun.cutoff, ProjectionRun.id)
                .limit(501)
            )
        )
        if len(runs) > 500:
            raise ValueError("Narrow the interval to at most 500 snapshots")
        # Match the public reader's newest completed run when versions share a cutoff.
        by_cutoff = {run.cutoff: run for run in runs}
        for run in by_cutoff.values():
            cutoff = run.cutoff.isoformat()
            if cutoff not in data["cutoffs"]:
                data["cutoffs"].append(cutoff)
            if not await _permitted(session, run.payload):
                data["export_gaps"].append({"reason": "snapshot_access_revoked", "cutoff": cutoff})
                continue
            version = await session.get(UniverseVersion, run.list_version)
            if (
                version is None
                or version.activated_at is None
                or max(version.effective_at, version.imported_at, version.activated_at) > run.cutoff
            ):
                data["export_gaps"].append(
                    {"reason": "roster_unavailable_at_cutoff", "cutoff": cutoff}
                )
                continue
            start_at = run.payload.get("window_start")
            if not start_at:
                previous_id = getattr(run, "previous_run_id", None)
                if previous_id:
                    previous = await session.get(ProjectionRun, previous_id)
                    if not previous or previous.cutoff >= run.cutoff:
                        data["export_gaps"].append(
                            {"reason": "window_unavailable", "cutoff": cutoff}
                        )
                        continue
                    start_at = previous.cutoff.isoformat()
                else:
                    start_at = (run.cutoff - timedelta(days=1)).isoformat()
            rosters.setdefault(
                run.list_version,
                {
                    "list_version": run.list_version,
                    "known_at": max(version.imported_at, version.activated_at).isoformat(),
                    "effective_at": version.effective_at.isoformat(),
                    "members": [
                        {k: company[k] for k in ("issuer_id", "ticker", "industry")}
                        for company in run.payload.get("companies", [])
                    ],
                },
            )
            gap_count = len(data["export_gaps"])
            references = add_events(data, run, events, assessments)
            coverage = dict(run.payload.get("coverage", {}))
            if "gaps" in coverage:
                coverage["gaps"] = sorted({gap.split(":", 1)[0] for gap in coverage["gaps"]})
            featured = [i for i in run.payload.get("industries", []) if i.get("companies")]
            display = [
                {
                    "industry": industry["industry"],
                    "issuer_id": company["issuer_id"],
                    "event_id": company["event_ids"][0],
                }
                for industry in featured[:REPORT_INDUSTRIES]
                for company in industry["companies"][:REPORT_COMPANIES]
                if company.get("event_ids")
            ]
            data["snapshots"].append(
                {
                    "cutoff": cutoff,
                    "run_id": run.id,
                    "window_start": start_at,
                    "display": display,
                    "list_version": run.list_version,
                    "score_version": run.payload.get("score_version"),
                    "coverage": {
                        k: coverage[k]
                        for k in ("eligible", "issuer_feeds_matched", "checked", "gaps")
                        if k in coverage
                    },
                    "references": references,
                    "incomplete": len(data["export_gaps"]) > gap_count,
                }
            )
    data.update(
        events=list(events.values()),
        assessments=list(assessments.values()),
        rosters=list(rosters.values()),
    )
    if companion:
        merge_companion(data, companion)
    for field in ("attention", "sessions", "prices", "labels"):
        if not data[field]:
            data["export_gaps"].append({"reason": "missing_" + field})
    data["export_gaps"].append({"reason": "completed_snapshots_only_costs_and_misses_incomplete"})
    if data["cutoffs"]:
        _validate(data)
    else:
        data["export_gaps"].append({"reason": "no_completed_runs"})
    return data


async def _run(args) -> None:
    factory = create_session_factory()
    try:
        data = await export_replay(
            factory,
            start=timestamp(args.start),
            end=timestamp(args.end),
            companion=load_dataset(args.companion) if args.companion else None,
        )
        encoded = json.dumps(data, indent=2)
        if len(encoded.encode()) > MAX_FILE_BYTES:
            raise ValueError("Export exceeds 10 MB; narrow the interval")
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as target:
            target.write(encoded + "\n")
        print(json.dumps({"snapshots": len(data["cutoffs"]), "gaps": data["export_gaps"]}))
    finally:
        await factory.kw["bind"].dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--companion", type=Path)
    try:
        asyncio.run(_run(parser.parse_args()))
    except (ValueError, OSError, SQLAlchemyError):
        parser.exit(2, "Invalid export range, companion data, or output path\n")


if __name__ == "__main__":
    main()
