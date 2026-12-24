"""Bounded evidence retrieval and review-only emerging theme candidates.

Vectors expand recall; they never assert a company relationship or publish a theme.
"""

import hashlib
import math
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.orm import aliased

from news_agent.ingestion.dedupe import content_hash
from news_agent.storage.models import Source
from news_agent.v2.models import EventIssuer, EventRevision, MarketObservation, Theme


def valid_embedding(vector) -> bool:
    try:
        return (
            len(vector) == 1536
            and all(math.isfinite(float(v)) for v in vector)
            and any(float(v) != 0 for v in vector)
        )
    except (TypeError, ValueError, OverflowError):
        return False


def evidence_query(cutoff: datetime):
    if cutoff.tzinfo is None:
        raise ValueError("cutoff must include a timezone")
    newer = aliased(MarketObservation)
    return (
        select(MarketObservation)
        .join(Source)
        .where(
            Source.owner_user_id.is_(None),
            Source.enabled.is_(True),
            MarketObservation.public.is_(True),
            MarketObservation.observed_at <= cutoff,
            MarketObservation.published_at <= cutoff,
            ~exists(
                select(newer.id).where(
                    newer.source_identity == MarketObservation.source_identity,
                    newer.provider_key == MarketObservation.provider_key,
                    newer.revision > MarketObservation.revision,
                    newer.observed_at <= cutoff,
                )
            ),
            MarketObservation.metadata_json["withdrawn"].as_boolean().is_not(True),
        )
    )


async def hybrid_search(
    session,
    query: str,
    *,
    cutoff: datetime,
    embedding=None,
    model: str | None = None,
    issuer_id: str | None = None,
    limit: int = 5,
) -> list[MarketObservation]:
    if not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    base = evidence_query(cutoff)
    if issuer_id:
        base = base.where(
            exists(
                select(EventIssuer.issuer_id)
                .join(EventRevision)
                .where(
                    EventIssuer.observation_id == MarketObservation.id,
                    EventIssuer.issuer_id == issuer_id,
                    EventIssuer.relationship == "direct",
                    EventRevision.known_at <= cutoff,
                )
            )
        )
    document = func.to_tsvector(
        "english", MarketObservation.title + " " + func.coalesce(MarketObservation.excerpt, "")
    )
    terms = func.plainto_tsquery("english", query[:1000])
    lexical = list(
        await session.scalars(
            base.where(document.op("@@")(terms))
            .order_by(func.ts_rank(document, terms).desc(), MarketObservation.id.desc())
            .limit(100)
        )
    )
    vector_rows = []
    if model and valid_embedding(embedding):
        vector_rows = list(
            await session.scalars(
                base.where(
                    MarketObservation.embedding_model == model,
                    MarketObservation.embedding.is_not(None),
                    MarketObservation.metadata_json["embedding_at"].as_string()
                    <= cutoff.astimezone(UTC).isoformat(),
                )
                .order_by(MarketObservation.embedding.cosine_distance(embedding))
                .limit(100)
            )
        )
    ranks, rows = defaultdict(float), {}
    for results in (lexical, vector_rows):
        for rank, row in enumerate(results, 1):
            ranks[row.id] += 1 / (60 + rank)
            rows[row.id] = row
    return [rows[key] for key in sorted(ranks, key=lambda k: (-ranks[k], -k))[:limit]]


STOP_WORDS = set(
    "the a an and or in on to of for with from at by as is are was be this "
    "that it its new says said stock stocks shares company market markets".split()
)


def candidate_phrases(title: str) -> set[str]:
    words = re.findall(r"[a-z][a-z-]{2,}", title.lower())
    return {
        " ".join(pair)
        for pair in zip(words, words[1:], strict=False)
        if not any(word in STOP_WORDS for word in pair)
    }


async def discover_themes(session, *, now: datetime | None = None, mode: str = "off") -> dict:
    if mode not in {"off", "observe", "publish"}:
        raise ValueError("invalid theme discovery mode")
    if mode == "off":
        return {"candidates": 0}
    now = now or datetime.now(UTC)
    rows = list(
        await session.scalars(
            evidence_query(now)
            .where(
                Source.config["discovery_enabled"].as_boolean().is_(True),
                MarketObservation.observed_at >= now - timedelta(hours=48),
                MarketObservation.metadata_json["historical_partial"].as_boolean().is_not(True),
            )
            .order_by(MarketObservation.id.desc())
            .limit(1000)
        )
    )
    themes = list(await session.scalars(select(Theme).where(Theme.known_at <= now)))
    known_aliases = {
        alias.lower() for theme in themes for alias in [theme.name, *(theme.aliases or [])]
    }
    groups = defaultdict(list)
    for row in rows:
        for phrase in candidate_phrases(row.title) - known_aliases:
            groups[phrase].append(row)
    saved = 0
    # Bounded review queue, never promote based on semantic proximity alone.
    for phrase, observations in sorted(groups.items(), key=lambda pair: -len(pair[1]))[:20]:
        if len({row.origin for row in observations}) < 3:
            continue
        if len({content_hash(row.title, row.excerpt) for row in observations}) < 3:
            continue
        key = "candidate:" + hashlib.sha256(phrase.encode()).hexdigest()[:32]
        from news_agent.v2.capture import _lock

        await _lock(session, key)
        if await session.get(Theme, (key, 1)):
            continue
        session.add(
            Theme(
                id=key,
                version=1,
                name=phrase[:128],
                aliases=[phrase],
                status="candidate",
                definition="Review required. Evidence observation IDs: "
                + ", ".join(str(row.id) for row in observations[:20]),
                known_at=now,
            )
        )
        saved += 1
    await session.flush()
    return {"candidates": saved}


async def attach_embedding(
    session, *, article_id: int, revision: int, embedding, model: str
) -> int:
    if not valid_embedding(embedding):
        raise ValueError("embedding must contain 1536 finite values and be nonzero")
    rows = list(
        await session.scalars(
            select(MarketObservation).where(
                MarketObservation.article_id == article_id,
                MarketObservation.article_revision == revision,
            )
        )
    )
    for row in rows:
        row.embedding, row.embedding_model = embedding, model
        row.metadata_json = {**row.metadata_json, "embedding_at": datetime.now(UTC).isoformat()}
    return len(rows)
