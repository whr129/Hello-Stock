"""One optional main-agent selection from an already ranked, permitted shortlist."""

import logging
from datetime import UTC, datetime
from typing import Literal

from pydantic import Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from news_agent.settings import Settings
from news_agent.v2.scoring import input_digest

from .budget import ProviderBudget
from .proposals import Sessions
from .provider import ProviderLaunch, call_provider, send_request
from .selection import Choice, selection_request

logger = logging.getLogger(__name__)


class RankingLaunch(ProviderLaunch):
    validated_skills: frozenset[Literal["daily-research", "weekly-review"]] = Field(min_length=1)


def configured(settings: Settings, skill: str) -> RankingLaunch | None:
    if not settings.discovery_ranking_launch_json:
        return None
    if settings.discovery_mode != "private" or not settings.openai_api_key:
        logger.warning("Ranking C unavailable · private mode or provider access missing")
        return None
    try:
        launch = RankingLaunch.model_validate_json(settings.discovery_ranking_launch_json)
        if settings.discovery_approval_launch_json:
            other = ProviderLaunch.model_validate_json(settings.discovery_approval_launch_json)
            if other.approved and (other.database, other.monthly_usd) != (
                launch.database,
                launch.monthly_usd,
            ):
                logger.warning("Ranking C unavailable · conflicting discovery budgets")
                return None
    except ValueError:
        logger.warning("Ranking C unavailable · invalid launch configuration")
        return None
    if not launch.approved or skill not in launch.validated_skills:
        return None
    if (
        launch.pricing.model != settings.chat_model
        or launch.roster != settings.discovery_capture_roster
    ):
        logger.warning("Ranking C unavailable · model or roster mismatch")
        return None
    return launch


async def _permissions(
    session: AsyncSession, rows: list[dict], roster: str, weekly: bool, cutoff: datetime
) -> str | None:
    # Model use is separate from private display. Check the entire supporting theme,
    # including other issuers behind a company card. Never fetch their text here.
    support = (
        await session.execute(
            text("""
                WITH selected AS (
                    SELECT DISTINCT id FROM discovery_read_support
                    WHERE (CASE WHEN :weekly THEN id ELSE id || '.' || issuer END)
                          = ANY(CAST(:ids AS text[]))
                )
                SELECT s.id, s.issuer, f.ref, p.id AS policy, p.rights_ref,
                       p.expires, p.uses, p.quote_limit,
                       (p.roster=:roster AND p.uses ? 'model' AND p.valid_from<=:cutoff
                        AND p.expires>:cutoff AND NOT s.locked AND s.status='approved'
                        AND NOT f.superseded AND f.validity='active' AND f.stance='support'
                        AND f.known_at<=:cutoff AND f.observed_at<=:cutoff
                        AND f.published_at<=:cutoff) AS allowed
                FROM selected JOIN discovery_read_support s USING (id)
                JOIN discovery_read_facts f ON f.event_id=s.event_id AND f.stance<>'reprint'
                JOIN discovery_passages x ON x.id=f.ref
                JOIN discovery_article_revisions a ON a.id=x.article_id
                JOIN discovery_source_policies p ON p.id=a.policy
                WHERE :roster=(SELECT id FROM discovery_rosters ORDER BY generation DESC LIMIT 1)
                ORDER BY s.id, s.issuer, f.ref LIMIT 201
            """),
            dict(ids=[r["id"] for r in rows], weekly=weekly, roster=roster, cutoff=cutoff),
        )
    ).all()
    if not support or len(support) > 200 or not all(s.allowed for s in support):
        return None
    for row in rows:
        themes = {s.id for s in support if (s.id if weekly else f"{s.id}.{s.issuer}") == row["id"]}
        if len(themes) != 1 or not set(row["refs"]) <= {s.ref for s in support if s.id in themes}:
            return None
    return input_digest(
        {
            "rights": [
                (s.id, s.ref, s.policy, s.rights_ref, s.uses, s.expires.isoformat(), s.quote_limit)
                for s in support
            ]
        }
    )


async def select_brief(
    sessions: Sessions,
    launch: RankingLaunch,
    api_key: str,
    skill: str,
    cutoff: datetime,
    rows: list[dict],
    limit: int,
) -> Choice | str:
    """Return a validated position list or an opaque fallback code. No retries."""
    if skill not in launch.validated_skills or not launch.approved:
        return "disabled"
    state = {
        "skill": skill,
        "limit": limit,
        "candidates": [
            {k: row[k] for k in ("title", "risk", "question", "source", "signals") if k in row}
            for row in rows
        ],
    }
    try:
        request = selection_request(state, launch.pricing.model)
    except ValueError:
        return "invalid_packet"

    async def authorize(session):
        return await _permissions(session, rows, launch.roster, skill == "weekly-review", cutoff)

    try:
        result = await call_provider(
            sessions,
            budget=ProviderBudget("production", launch.monthly_usd, True, launch.database),
            worker="production",
            request=request,
            pricing=launch.pricing,
            authorize=authorize,
            respond=lambda packet: send_request(api_key, packet),
            clock=lambda: datetime.now(UTC),
        )
    except ValueError:
        return "invalid_pricing"
    except PermissionError:
        return "denied"
    except SQLAlchemyError:
        return "ledger_unavailable"
    return result.choice if result.choice is not None else result.status
