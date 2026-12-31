"""Bounded evidence retrieval and review-only emerging theme candidates.

Vectors expand recall; they never assert a company relationship or publish a theme.
"""

import asyncio
import hashlib
import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select, text
from sqlalchemy.orm import aliased, defer

from news_agent.ingestion.dedupe import REWRITE_WINDOW
from news_agent.ingestion.polling import poll_time
from news_agent.research.extraction import sector_keywords_from_settings
from news_agent.settings import Settings
from news_agent.storage.models import Source
from news_agent.v2.models import EventIssuer, EventRevision, MarketObservation, Theme
from news_agent.v2.registry import load_registry
from news_agent.v2.theme_candidates import candidate_phrases as candidate_phrases
from news_agent.v2.theme_candidates import group_news, story_matches


def valid_embedding(vector) -> bool:
    try:
        return (
            len(vector) == 1536
            and all(math.isfinite(float(v)) for v in vector)
            and any(float(v) != 0 for v in vector)
        )
    except (TypeError, ValueError, OverflowError):
        return False


def _latest_public(cutoff: datetime):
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


def evidence_query(cutoff: datetime):
    return _latest_public(cutoff).where(MarketObservation.published_at <= cutoff)


async def group_captured(session, batch: list[MarketObservation]) -> dict[str, int]:
    """Annotate new receipts once, inside their capture transaction and collection scope."""
    from news_agent.v2.capture import _lock

    cutoff = max(row.observed_at for row in batch)
    fresh = {row.id for row in batch}
    meta = MarketObservation.metadata_json
    if batch[0].published_at is None:
        scope = batch[0].metadata_json["scope_id"]
        query = _latest_public(cutoff).where(
            Source.provider == "gdelt_gal",
            Source.id == batch[0].source_id,
            meta["scope_id"].as_string() == scope,
            meta["discovery_only"].as_boolean().is_(True),
            MarketObservation.eligible.is_(False),
            MarketObservation.published_at.is_(None),
        )
    else:
        await _lock(session, "rss:story-groups")
        query = evidence_query(cutoff).where(
            Source.provider == "rss",
            Source.config["discovery_enabled"].as_boolean().is_(True),
            MarketObservation.published_at >= cutoff - REWRITE_WINDOW,
        )
    # Always include this poll, even if a busy source fills the historical sample.
    query = query.where(
        MarketObservation.observed_at >= cutoff - REWRITE_WINDOW,
        MarketObservation.revision == 1,
        meta["historical_partial"].as_boolean().is_(False),
        meta["partial_history"].as_boolean().is_(False),
    )
    lexemes = func.tsvector_to_array(func.to_tsvector("english", MarketObservation.title))
    if not any(row.embedding_model for row in batch):
        query = query.options(defer(MarketObservation.embedding))
    rows = (await session.execute(
        query.add_columns(lexemes)
        .order_by(MarketObservation.id.in_(fresh).desc(), MarketObservation.id.desc())
        .limit(1000 + len(fresh))
    )).all()
    dense = await _dense_neighbors(session, rows, cutoff, fresh)
    registry = await load_registry(session)
    groups, _ = await asyncio.to_thread(story_matches, rows[::-1], dense, registry, fresh)
    counts = {"exact": 0, "hybrid": 0}
    for row in batch:
        if row.id in groups:
            root, method = groups[row.id]
            row.metadata_json = {**row.metadata_json, "story_root_id": root, "story_match": method}
            counts[method] += 1
    return counts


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


async def _dense_neighbors(
    session, rows, now: datetime, fresh: set[int] | None = None
) -> dict[int, list[int]]:
    if fresh is not None and not any(row.embedding_model for row, _ in rows if row.id in fresh):
        return {}
    ids = [
        row.id
        for row, _ in rows
        if row.embedding_model
        and valid_embedding(row.embedding)
        and (stamp := poll_time(row.metadata_json.get("embedding_at")))
        and row.observed_at <= stamp <= now
    ]
    targets = ids if fresh is None else [key for key in ids if key in fresh]
    if len(ids) < 2 or not targets:
        return {key: [] for key in targets}
    # Rank within the authorized batch only. Unrelated embeddings must never change the shortlist.
    result = await session.execute(
        text("""
        WITH batch AS MATERIALIZED (
            SELECT id, embedding_model, embedding FROM market_observations
            WHERE id = ANY(CAST(:ids AS integer[]))
        )
        SELECT b.id, ARRAY(
            SELECT p.id FROM batch p
            WHERE p.id < b.id AND p.embedding_model = b.embedding_model
            ORDER BY p.embedding <=> b.embedding, p.id LIMIT 10
        ) FROM batch b WHERE b.id = ANY(CAST(:targets AS integer[]))
    """),
        {"ids": ids, "targets": targets},
    )
    return dict(result.all())


async def discover_themes(
    session, *, now: datetime | None = None, mode: str = "off", settings: Settings | None = None
) -> dict:
    if mode not in {"off", "observe", "publish"}:
        raise ValueError("invalid theme discovery mode")
    if mode == "off":
        return {"candidates": 0}
    now = now or datetime.now(UTC)
    since = now - timedelta(hours=48)
    lexemes = func.tsvector_to_array(func.to_tsvector("english", MarketObservation.title))
    rows = (
        await session.execute(
            evidence_query(now)
            .add_columns(lexemes)
            .where(
                Source.config["discovery_enabled"].as_boolean().is_(True),
                MarketObservation.origin != "",
                MarketObservation.observed_at >= since,
                MarketObservation.published_at >= since,
                MarketObservation.metadata_json["historical_partial"].as_boolean().is_(False),
                MarketObservation.metadata_json["partial_history"].as_boolean().is_(False),
                MarketObservation.metadata_json["publication_time_recovered"]
                .as_boolean()
                .is_not(True),
            )
            .order_by(MarketObservation.id.desc())
            .limit(1000)
        )
    ).all()
    dense = await _dense_neighbors(session, rows, now)
    leads, stats = await asyncio.to_thread(
        group_news, rows[::-1], dense, sector_keywords_from_settings(settings)
    )
    themes = list(await session.scalars(select(Theme).where(Theme.known_at <= now)))
    known_aliases = {
        alias.lower() for theme in themes for alias in [theme.name, *(theme.aliases or [])]
    }
    saved = 0
    for phrase, ids in leads:
        if saved >= 20:
            break
        if phrase in known_aliases:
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
                + ", ".join(str(key_id) for key_id in ids[:20]),
                known_at=now,
            )
        )
        saved += 1
    await session.flush()
    return {"candidates": saved, **stats}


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
