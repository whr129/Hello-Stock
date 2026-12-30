"""Read current public discovery leads without promoting them to verified evidence."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy import exists, func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import aliased

from news_agent.bot.public_evidence import display_evidence
from news_agent.storage.models import Source
from news_agent.v2.capture import source_identity
from news_agent.v2.headlines import GAL, IDENTITY, Scope, valid_source
from news_agent.v2.models import MarketObservation, SourceCursor
from news_agent.v2.pool import attributed_leads, rank_leads, rank_leads_b2


async def pool_evidence(
    factory: async_sessionmaker,
    now: datetime,
    *,
    since: datetime | None = None,
    query: str = "",
    observation_id: int | None = None,
    ranking: Literal["B", "B2"] = "B",
) -> list[dict]:
    if now.utcoffset() is None:
        raise ValueError("Pool lookup requires an aware cutoff")
    if observation_id is not None and (type(observation_id) is not int or observation_id <= 0):
        raise ValueError("Invalid observation reference")
    if since is not None and (
        observation_id is not None
        or since.utcoffset() is None
        or not timedelta() <= now - since <= timedelta(days=7, hours=1)
    ):
        raise ValueError("Invalid pool window")
    start = since or now - timedelta(days=7)
    lookback = timedelta(days=1) if ranking == "B2" else timedelta()
    async with factory.begin() as session:
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        await session.execute(text("SET LOCAL statement_timeout='1500ms'"))
        source = await session.scalar(select(Source).where(Source.url == GAL))
        cursor = await session.get(SourceCursor, IDENTITY)
        if source is None or not valid_source(source) or cursor is None:
            return []
        state = cursor.cursor
        try:
            scope = Scope.model_validate({"members": state.get("members")})
        except ValidationError:
            return []
        if state.get("scope_id") != scope.manifest()["scope_id"]:
            return []
        target = None
        if query and observation_id is None:
            term = " ".join(query.split()).removeprefix("$").casefold()
            matches = {
                m.ticker
                for m in scope.members
                for name in (m.ticker, m.name, *m.aliases, *m.news_names)
                if name.casefold() == term
            }
            if len(matches) != 1:
                return []
            target = matches.pop()
        active = {member.ticker for member in scope.members}
        newer = aliased(MarketObservation)
        base = select(
            MarketObservation.id,
            MarketObservation.title,
            MarketObservation.url,
            MarketObservation.observed_at,
            MarketObservation.metadata_json,
        ).where(
            MarketObservation.source_id == source.id,
            MarketObservation.source_identity == source_identity(source),
            MarketObservation.public.is_(True),
            MarketObservation.eligible.is_(False),
            MarketObservation.published_at.is_(None),
            MarketObservation.article_id.is_(None),
            MarketObservation.excerpt.is_(None),
            MarketObservation.provider_key == MarketObservation.url,
            MarketObservation.observed_at <= now,
            MarketObservation.metadata_json["discovery_only"].as_boolean().is_(True),
            MarketObservation.metadata_json["scope_id"].as_string() == state["scope_id"],
            MarketObservation.metadata_json["withdrawn"].as_boolean().is_not(True),
            ~exists(
                select(newer.id).where(
                    newer.source_identity == MarketObservation.source_identity,
                    newer.provider_key == MarketObservation.provider_key,
                    newer.revision > MarketObservation.revision,
                    newer.observed_at <= now,
                )
            ),
        )
        if observation_id is not None:
            base = base.where(MarketObservation.id == observation_id)
        else:
            base = base.where(MarketObservation.observed_at >= start - lookback)
            if target:
                base = base.where(MarketObservation.metadata_json["tickers"].contains([target]))
            # Spread the bounded sample across UTC hours instead of dropping older busy days.
            sampled = base.add_columns(
                func.row_number()
                .over(
                    partition_by=func.date_trunc(
                        "hour", func.timezone("UTC", MarketObservation.observed_at)
                    ),
                    order_by=(
                        MarketObservation.observed_at.desc(),
                        MarketObservation.id.desc(),
                    ),
                )
                .label("hour_rank")
            ).subquery()
            base = (
                select(sampled)
                .where(sampled.c.hour_rank <= 40)
                .order_by(
                    sampled.c.observed_at.desc(),
                    sampled.c.id.desc(),
                )
                .limit(6800 + 960 * lookback.days)
            )
        rows = list(await session.execute(base))

    candidates = []
    for row in rows:
        tickers = row.metadata_json.get("tickers")
        if (
            not isinstance(tickers, list)
            or not tickers
            or any(not isinstance(ticker, str) or ticker not in active for ticker in tickers)
        ):
            continue
        display = display_evidence(row.title, row.url or "")
        if display is None:
            continue
        title, url = display
        candidates.append(
            {
                "id": str(row.id),
                "title": title,
                "url": url,
                "observed_at": row.observed_at,
                "tickers": tickers,
            }
        )
    leads = attributed_leads(candidates, scope.members, target=target)
    if observation_id is not None:
        # A saved observation remains addressable even if its ticker was incidental.
        selected = leads or [dict(row, tickers=[]) for row in candidates]
    elif ranking == "B2":
        selected = rank_leads_b2(leads, since=start, now=now)
    else:
        selected = rank_leads(leads, limit=10)
    cards = []
    for row in selected:
        host = (urlsplit(row["url"]).hostname or "").removeprefix("www.")
        stamp = row["observed_at"].astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        hints = ", ".join(row["tickers"][:3])
        if len(row["tickers"]) > 3:
            hints += "…"
        attribution = f"Possible match · {hints}" if hints else "No current company match"
        cards.append(
            {
                "id": row["id"],
                "title": row["title"],
                "source": f"{attribution}\n{host} · Observed {stamp}\n{row['url']}",
                "publisher": host,
                "refs": [f"news:{row['id']}"],
                "risk": "",
                "question": "",
                "pool": True,
            }
        )
    return cards
