"""Owner-requested status and private leads. Reads never send or change state."""

import os
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import aliased

from news_agent.discovery.models import reservations
from news_agent.discovery.ranking_c import configured
from news_agent.settings import Settings
from news_agent.storage.models import RuntimeRun, Source
from news_agent.v2.discovery import evidence_query
from news_agent.v2.health import health_report
from news_agent.v2.models import MarketObservation, Theme


def _stamp(value: datetime | None) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if value else "unavailable"


def _references(definition: str) -> set[int]:
    match = re.fullmatch(
        r"Review required\. Evidence observation IDs: (\d+(?:, \d+){2,19})", definition
    )
    return {int(value) for value in match[1].split(", ")} if match else set()


async def _discovery_state(factory: async_sessionmaker, now: datetime) -> dict:
    async with factory.begin() as session:
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        await session.execute(text("SET LOCAL statement_timeout='10s'"))
        sweep = await session.scalar(
            select(RuntimeRun)
            .where(
                RuntimeRun.workflow == "theme_discovery",
                RuntimeRun.trigger == "scheduler",
                RuntimeRun.started_at <= now,
            )
            .order_by(RuntimeRun.started_at.desc(), RuntimeRun.id.desc())
            .limit(1)
        )
        sources = await session.scalar(
            select(func.count())
            .select_from(Source)
            .where(
                Source.owner_user_id.is_(None),
                Source.enabled.is_(True),
                Source.config["discovery_enabled"].as_boolean().is_(True),
            )
        )
        verified = await session.scalar(
            text("""
                WITH current_roster AS (
                    SELECT roster FROM discovery_read_coverage
                    WHERE registered_at <= :at AND effective <= :at
                    ORDER BY roster_generation DESC LIMIT 1
                )
                SELECT count(DISTINCT issuer) FROM discovery_read_coverage
                JOIN current_roster USING (roster) WHERE status='verified' AND permitted
            """),
            {"at": now},
        )
        used, unsettled = (
            await session.execute(
                select(
                    func.coalesce(
                        func.sum(reservations.c.actual).filter(
                            reservations.c.status == "settled",
                            reservations.c.ledger == "provider:production:" + now.strftime("%Y-%m"),
                        ),
                        0,
                    ),
                    func.count().filter(reservations.c.status != "settled"),
                ).where(reservations.c.ledger.startswith("provider:production:"))
            )
        ).one()
        newer = aliased(Theme)
        leads = list(
            await session.scalars(
                select(Theme)
                .where(
                    Theme.status == "candidate",
                    Theme.known_at.between(now - timedelta(hours=48), now),
                    ~exists(
                        select(newer.id).where(
                            newer.id == Theme.id,
                            newer.version > Theme.version,
                            newer.known_at <= now,
                        )
                    ),
                )
                .order_by(Theme.known_at.desc(), Theme.id)
                .limit(20)
            )
        )
        references = {lead.id: _references(lead.definition) for lead in leads}
        ids = set().union(*references.values())
        evidence = (
            list(
                await session.scalars(
                    evidence_query(now).where(
                        MarketObservation.id.in_(ids),
                        Source.config["discovery_enabled"].as_boolean().is_(True),
                        MarketObservation.published_at >= now - timedelta(hours=48),
                        MarketObservation.metadata_json["historical_partial"]
                        .as_boolean()
                        .is_(False),
                        MarketObservation.metadata_json["partial_history"].as_boolean().is_(False),
                    )
                )
            )
            if ids
            else []
        )
        rows = {row.id: row for row in evidence}
        labels = []
        for lead in leads:
            refs = references[lead.id]
            if len(refs) < 3 or not refs <= rows.keys():
                continue
            hosts = {rows[key].origin.lower().removeprefix("www.") for key in refs}
            if "" in hosts or len(hosts) < 3:
                continue
            label = " ".join(lead.name.split())[:100]
            if re.fullmatch(r"[\w .+-]+", label):
                labels.append(label)
            if len(labels) == 3:
                break
        return {
            "sources": sources,
            "verified": verified,
            "used": used,
            "unsettled": unsettled,
            "leads": labels,
            "sweep": sweep,
        }


async def research_status(
    factory: async_sessionmaker, settings: Settings, *, discovery: bool = False
) -> str:
    """The Telegram host must authenticate the private owner before calling."""
    now = datetime.now(UTC)
    state = await _discovery_state(factory, now)
    sweep = state["sweep"]
    stamp = _stamp(sweep.started_at if sweep else None)
    status = (
        sweep.status
        if sweep
        and sweep.status
        in {
            "running",
            "completed",
            "completed_with_errors",
            "failed",
            "cancelled",
        }
        else "unavailable"
    )
    lines = [f"Research status · {_stamp(now)}"]
    if not discovery:
        build = re.search(r"@sha256:([a-f0-9]{64})$", os.getenv("NEWS_AGENT_IMAGE", ""))
        if build:
            lines.append(f"Build · {build[1][:12]}")
        health = await health_report(factory, settings, now=now)
        collection, scheduler = health["collection_current"], health["scheduler_current"]
        poll = health["fast_collection_24h"]["last_successful_poll"]
        issuers = health["feeds"].get("issuer_release", {})
        skills = [
            label
            for skill, label in (("daily-research", "daily"), ("weekly-review", "weekly"))
            if configured(settings, skill)
        ]
        ranking = (
            "B only" if not skills else "C configured for " + " and ".join(skills) + ", B fallback"
        )
        lines.extend(
            [
                f"Last successful news poll · {_stamp(poll)}",
                f"Report ranking · {ranking}",
                f"Public sources · {collection['active_sources']} enabled, "
                f"{collection['current_errors']} current errors",
                f"Issuer feeds · {issuers.get('fresh', 0)}/{issuers.get('approved', 0)} fresh",
                f"Verified issuers with current access · {state['verified']}",
                f"Scheduler · {scheduler['failed_workflows']} failed, "
                f"{scheduler['partial_workflows']} partial, "
                f"{scheduler['running_over_15_minutes']} overdue",
            ]
        )
    lines.extend(
        [
            f"Discovery · {settings.theme_discovery_mode}, {state['sources']} opted-in sources",
            f"Last discovery sweep · {stamp} · {status}",
        ]
    )
    if discovery:
        summary = sweep.summary or "" if sweep else ""
        for key, label in (
            ("observations", "Observations"),
            ("exact_copies", "Exact copies"),
            ("hybrid_copies", "Verified rewrites"),
            ("candidates", "New candidates"),
        ):
            match = re.search(rf"'{key}': ([0-9]{{1,9}})(?:[,}}])", summary)
            if match:
                lines.append(f"{label} · {match[1]}")
        lines.append("Private leads · require issuer verification and approval")
        lines.extend(f"• {label}" for label in state["leads"])
        if not state["leads"]:
            lines.append("No recent candidates with currently accessible evidence.")
    lines.extend(
        [
            f"Discovery spend · ${state['used']:.4f} this UTC month, $5 ceiling, "
            f"{state['unsettled']} unsettled calls",
            (
                "Automatic approval configured. "
                if settings.discovery_approval_launch_json
                else "Automatic approval activation pending. "
            )
            + "New discovery notifications pending.",
            "Use /research for verified cases or /evidence_today for public headlines.",
        ]
    )
    return "\n".join(lines)
