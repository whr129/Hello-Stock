"""Owner-requested public press links, kept separate from verified research."""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, urlsplit

from sqlalchemy import and_, or_, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from news_agent.agent.guardrails import contains_financial_advice_terms
from news_agent.ingestion.dedupe import exact_content_key
from news_agent.ingestion.feeds import is_census_feed, valid_indicator
from news_agent.research.extraction import (
    _alias_map_from_settings,
    extract_themes,
    sector_keywords_from_settings,
)
from news_agent.research.web_search import canonicalize_public_url
from news_agent.settings import get_settings
from news_agent.storage.models import Article, Source
from news_agent.v2.discovery import evidence_query
from news_agent.v2.models import MarketObservation
from news_agent.v2.pool import headline_mentions
from news_agent.v2.registry import load_registry
from news_agent.v2.telegram import _plain_text
from news_agent.v2.theme_candidates import story_matches


def _publisher(
    url: str, author: str | None, metadata: dict, excerpt: str | None
) -> tuple[str, str]:
    """Use explicit attribution, never a company mentioned in a headline."""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    publisher = metadata.get("publisher")
    if isinstance(publisher, dict):
        publisher = publisher.get("name")
    credited = [author, publisher, metadata.get("provider_source")]
    fool = any(
        isinstance(value, str)
        and re.fullmatch(r"(?:.+,\s*)?(?:the )?motley fool", value.strip(), re.I)
        for value in credited
    )
    fool = fool or bool(
        re.search(
            r"(?:originally (?:published|appeared) (?:on|in)|provided by|written by) "
            r"(?:the )?Motley Fool\b|The Motley Fool has a disclosure policy\b",
            excerpt or "",
            re.I,
        )
    )
    if host == "fool.com" or host.endswith(".fool.com") or fool:
        label = "The Motley Fool"
        if host != "fool.com" and not host.endswith(".fool.com"):
            label += f" via {host}"
        return "fool.com", label
    if host == "nasdaq.com" or host.endswith(".nasdaq.com"):
        return "nasdaq.com", f"{host} (original publisher unavailable)"
    return host, host


def display_evidence(title: str, raw_url: str) -> tuple[str, str] | None:
    """Apply the shared public headline and link display guards."""
    if len(raw_url) > 2048 or re.search(r"[\s\x00-\x1f]", raw_url):
        return None
    try:
        url = canonicalize_public_url(raw_url)
    except ValueError:
        return None
    if not url.startswith("https://") or any(
        re.search(r"token|signat|credential|secret|key|auth|password|session|^sig$", k, re.I)
        for k, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True)
    ):
        return None
    title = _plain_text(title, 220)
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
        return None
    return title, url


def public_headlines(now: datetime):
    """Shared visibility boundary for search, saved links and the digest."""
    return evidence_query(now).where(
        Source.config["discovery_enabled"].as_boolean().is_(True),
        MarketObservation.metadata_json["historical_partial"].as_boolean().is_(False),
        MarketObservation.metadata_json["partial_history"].as_boolean().is_(False),
        MarketObservation.metadata_json["publication_time_recovered"].as_boolean().is_not(True),
    )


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
    base = public_headlines(now)
    if since is not None:
        if (
            observation_id is not None
            or since.utcoffset() is None
            or not timedelta() <= now - since <= timedelta(days=7, hours=1)
        ):
            raise ValueError("Invalid public press window")
        base = base.where(MarketObservation.published_at >= since)
    async with factory.begin() as session:
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        await session.execute(text("SET LOCAL statement_timeout='10s'"))
        broad = since is not None and not query
        settings = get_settings()
        registry = await load_registry(session) if observation_id is None else None
        aliases = {} if registry else _alias_map_from_settings(settings)
        if broad:
            keywords = sector_keywords_from_settings(settings)
        elif observation_id is not None:
            base = base.where(MarketObservation.id == observation_id)
        else:
            query = " ".join(query.split()).strip("$")
            if not query or len(query) > 128 or not re.fullmatch(r"[\w .+-]+", query):
                return []
            company = registry.find(query) if registry else None
            if company:
                terms = set(company.identifiers)
            else:
                ticker = aliases.get(query.lower(), query.upper())
                terms = {query, *(name for name, symbol in aliases.items() if symbol == ticker)}
                if ticker in aliases.values():
                    terms.add(ticker)
            base = base.where(
                MarketObservation.published_at >= now - timedelta(days=7),
                or_(*(
                    MarketObservation.title.op("~*")(rf"\m{re.escape(term)}\M") for term in terms
                )),
            )
        rows = list(
            await session.execute(
                base.select_from(MarketObservation)
                .add_columns(Article.author, Article.provider_metadata, Source)
                .outerjoin(
                    Article,
                    and_(
                        Article.id == MarketObservation.article_id,
                        Article.revision == MarketObservation.article_revision,
                    ),
                )
                .order_by(MarketObservation.published_at.desc(), MarketObservation.id.desc())
                .limit(150 if broad else 50)
            )
        )
    roots = {row.id: row.metadata_json.get("story_root_id", row.id) for row, *_ in rows}
    grouped, _ = story_matches([(row, []) for row, *_ in reversed(rows)], {})
    candidates, urls, copies, stories = [], set(), set(), set()
    for row, author, metadata, source in rows:
        display = display_evidence(row.title, row.url or "")
        if display is None:
            continue
        title, url = display
        story = roots[grouped[row.id][0] if row.id in grouped else row.id]
        indicator = (
            row.provider_key
            if is_census_feed(source) and valid_indicator(url, row.provider_key)
            else None
        )
        if (url, indicator) in urls or story in stories:
            continue
        copy = (
            row.metadata_json.get("copy_key")
            if len(row.excerpt or "") >= 8000
            else (exact_content_key(row.title, row.excerpt))
        )
        if copy and copy in copies:
            continue
        matches = set()
        if broad:
            # Diversify explicit headline lookups without asserting issuer exposure.
            if registry:
                names = {m.ticker for m in registry.members if headline_mentions(m, title)}
            else:
                names = {
                    ticker
                    for name, ticker in aliases.items()
                    if re.search(rf"\b{re.escape(name)}\b", title, re.I)
                    or re.search(rf"\b{re.escape(ticker)}\b", title)
                }
            matches = names or set(extract_themes(title, keywords))
            if not matches:
                continue
        urls.add((url, indicator))
        stories.add(story)
        if copy:
            copies.add(copy)
        published = row.published_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
        publisher, label = _publisher(url, author, metadata or {}, row.excerpt)
        candidates.append(
            (
                publisher,
                matches,
                {
                    "id": str(row.id),
                    "title": title,
                    "source": f"{label} · {published}\n{url}",
                    "publisher": publisher if publisher != "nasdaq.com" else None,
                    "refs": [f"news:{row.id}"],
                    "risk": "",
                    "question": "",
                },
            )
        )
    items, publishers, topics, selected = [], set(), set(), set()
    # First prefer distinct publishers; then fill remaining slots with relevant
    # articles from repeated publishers, without claiming independent events.
    for diversify in (True, False):
        for publisher, matches, item in candidates:
            if item["id"] in selected or matches & topics:
                continue
            if diversify and publisher in publishers:
                continue
            items.append(item)
            selected.add(item["id"])
            publishers.add(publisher)
            topics.update(matches)
            if len(items) == 3:
                return items
    return items
