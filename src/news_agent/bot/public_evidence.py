"""Explicit owner lookup of public press links. Never an approved research fallback."""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import or_, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from news_agent.agent.guardrails import contains_financial_advice_terms
from news_agent.ingestion.dedupe import exact_content_key
from news_agent.research.extraction import (
    _alias_map_from_settings,
    extract_themes,
    sector_keywords_from_settings,
)
from news_agent.research.web_search import canonicalize_public_url
from news_agent.settings import get_settings
from news_agent.storage.models import Source
from news_agent.v2.discovery import evidence_query
from news_agent.v2.models import MarketObservation
from news_agent.v2.telegram import _plain_text


async def public_evidence(
    factory: async_sessionmaker,
    query: str,
    now: datetime,
    *,
    observation_id: int | None = None,
    since: datetime | None = None,
) -> list[dict]:
    if now.utcoffset() is None:
        raise ValueError("Evidence lookup requires an aware cutoff")
    if observation_id is not None and (type(observation_id) is not int or observation_id <= 0):
        raise ValueError("Invalid observation reference")
    base = evidence_query(now).where(
        Source.config["discovery_enabled"].as_boolean().is_(True),
        MarketObservation.metadata_json["historical_partial"].as_boolean().is_(False),
        MarketObservation.metadata_json["partial_history"].as_boolean().is_(False),
        MarketObservation.metadata_json["publication_time_recovered"].as_boolean().is_not(True),
    )
    if since is not None:
        if (
            observation_id is not None
            or query
            or not timedelta() <= now - since <= timedelta(hours=25)
        ):
            raise ValueError("Invalid daily press window")
        settings = get_settings()
        aliases = _alias_map_from_settings(settings)
        keywords = sector_keywords_from_settings(settings)
        base = base.where(MarketObservation.published_at >= since)
    elif observation_id is not None:
        base = base.where(MarketObservation.id == observation_id)
    else:
        query = " ".join(query.split()).strip("$")
        if not query or len(query) > 128 or not re.fullmatch(r"[\w .+-]+", query):
            return []
        aliases = _alias_map_from_settings(get_settings())
        ticker = aliases.get(query.lower(), query.upper())
        terms = {query, *(name for name, symbol in aliases.items() if symbol == ticker)}
        if ticker in aliases.values():
            terms.add(ticker)
        base = base.where(
            MarketObservation.published_at >= now - timedelta(days=7),
            or_(*(MarketObservation.title.op("~*")(rf"\m{re.escape(term)}\M") for term in terms)),
        )
    async with factory.begin() as session:
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        await session.execute(text("SET LOCAL statement_timeout='10s'"))
        rows = list(
            await session.scalars(
                base.order_by(
                    MarketObservation.published_at.desc(), MarketObservation.id.desc()
                ).limit(150 if since is not None else 50)
            )
        )
    items, urls, copies, topics = [], set(), set(), set()
    for row in rows:
        raw_url = row.url or ""
        if len(raw_url) > 2048 or re.search(r"[\s\x00-\x1f]", raw_url):
            continue
        try:
            url = canonicalize_public_url(raw_url)
        except ValueError:
            continue
        if not url.startswith("https://") or url in urls:
            continue
        title = _plain_text(row.title, 220)
        title = "".join(c for c in title if c.isprintable())
        if (
            not title
            or contains_financial_advice_terms(title)
            or re.search(
                r"ignore (?:all |previous |prior )*(?:instructions|rules)|system prompt|"
                r"developer message|api[_ -]?key|password|<\|",
                title,
                re.I,
            )
        ):
            continue
        copy = (
            row.metadata_json.get("copy_key")
            if len(row.excerpt or "") >= 8000
            else (exact_content_key(row.title, row.excerpt))
        )
        if copy and copy in copies:
            continue
        if since is not None:
            # Diversify explicit headline lookups without asserting issuer exposure.
            names = {
                ticker
                for name, ticker in aliases.items()
                if re.search(rf"\b{re.escape(name)}\b", title, re.I)
                or re.search(rf"\b{re.escape(ticker)}\b", title)
            }
            matches = names or set(extract_themes(title, keywords))
            if not matches or matches & topics:
                continue
            topics.update(matches)
        urls.add(url)
        if copy:
            copies.add(copy)
        published = row.published_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        items.append(
            {
                "id": str(row.id),
                "title": title,
                "source": f"{urlsplit(url).hostname} · {published}\n{url}",
                "refs": [f"news:{row.id}"],
                "risk": "",
                "question": "",
            }
        )
        if len(items) == 3:
            break
    return items
