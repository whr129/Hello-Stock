"""Append source revisions and run a resumable, provider-free legacy backfill."""

import argparse
import asyncio
import hashlib
import json
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import func, select

from news_agent.ingestion.cleaning import feed_update_time
from news_agent.ingestion.dedupe import content_hash, exact_content_key, normalize_title
from news_agent.storage.models import Article, ArticleEmbedding, Source
from news_agent.storage.queries import distinct_on
from news_agent.v2.event_status import EventStatus
from news_agent.v2.models import (
    EventEvidence,
    EventIssuer,
    EventRevision,
    MarketObservation,
    SourceCursor,
)

PUBLIC_METADATA = frozenset(
    {
        "issuer_id",
        "issuer_ticker",
        "discovery_only",
        "scope_id",
        "feed_time",
        "accession_number",
        "publication_time_recovered",
        "publication_date",
        "publication_time_precision",
        "publication_time_source",
        "filing_form",
        "fiscal_period",
        "filing_items",
        "release_id",
        "event_type",
        "published_raw",
        "updated_raw",
        "provider_key",
        "withdrawn",
        "tickers",
        "updated_parsed",
    }
)


def item_metadata(item) -> dict:
    metadata = dict(item.metadata or {})
    raw = dict(item.raw_payload or {})
    metadata.update({key: raw[key] for key in PUBLIC_METADATA if key in raw})
    metadata["provider_key"] = str(item.external_id or item.url)
    for raw_key, key in (("published", "published_raw"), ("updated", "updated_raw")):
        if isinstance(raw.get(raw_key), str):
            metadata[key] = raw[raw_key][:200]
    metadata.pop("updated_parsed", None)
    if updated := feed_update_time(raw):
        metadata["updated_parsed"] = updated.isoformat()
    return metadata


def public_url(value: str) -> bool:
    try:
        url = urlsplit(value)
        return bool(
            url.scheme in {"https", "http"}
            and url.hostname
            and not url.username
            and not url.password
        )
    except ValueError:
        return False


def source_identity(source: Source) -> str:
    return f"source:{source.id}"


async def _lock(session, key: str) -> None:
    value = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big", signed=True)
    await session.execute(select(func.pg_advisory_xact_lock(value)))


def event_key(metadata: dict, url: str, title: str, text: str) -> str:
    # Exact copies share identity. Wider semantic grouping requires reviewed evidence.
    accession = metadata.get("accession_number")
    if isinstance(accession, str) and re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
        return "accession:" + accession
    release = metadata.get("release_id")
    if isinstance(release, str) and release:
        return content_hash(urlsplit(url).hostname or "", release)
    if not text.strip() or normalize_title(title) == normalize_title(text):
        return "link:" + hashlib.sha256(url.encode()).hexdigest()
    return "text:" + content_hash(title, text)


async def capture_item(
    session,
    source: Source,
    *,
    url: str,
    title: str,
    text: str,
    published_at: datetime | None,
    metadata: dict,
    article: Article | None = None,
    eligible: bool = True,
    observed_at: datetime | None = None,
    historical: bool = False,
    archive_before: datetime | None = None,
    story_batch: list[MarketObservation] | None = None,
) -> MarketObservation | None:
    if source.owner_user_id is not None or not source.enabled or not public_url(url):
        return None
    now = observed_at or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("observed_at must include a timezone")
    identity = source_identity(source)
    provider_key = str(metadata.get("provider_key") or url)[:2048]
    await _lock(session, identity + provider_key)
    prior = await session.scalar(
        select(MarketObservation)
        .where(
            MarketObservation.source_identity == identity,
            MarketObservation.provider_key == provider_key,
        )
        .order_by(MarketObservation.revision.desc())
        .limit(1)
    )
    if historical and prior is not None:
        return prior
    if published_at is not None:
        published_at = (
            published_at.replace(tzinfo=UTC)
            if published_at.tzinfo is None
            else published_at.astimezone(UTC)
        )
    # Classify issuer releases once, under the provider-item lock. A live release
    # can still be corrected after its original publication ages out of scoring.
    stale = archive_before is not None and (published_at is None or published_at < archive_before)
    if archive_before is not None and not historical:
        historical = prior.metadata_json.get("historical_partial") is True if prior else stale
    historical = historical or metadata.get("publication_time_recovered") is True
    safe_metadata = {key: metadata[key] for key in PUBLIC_METADATA if key in metadata}
    safe_metadata["historical_partial"] = historical
    safe_metadata["partial_history"] = historical
    digest = content_hash(
        title, text, str(published_at), json.dumps(safe_metadata, sort_keys=True, default=str)
    )
    if prior is not None and prior.fingerprint == digest:
        # A pre-0024 receipt can still point to the article shared by several indicators.
        if article is None or not article.feed_item_id or (
            prior.article_id == article.id and prior.article_revision == article.revision
        ):
            return prior
    if prior is not None:
        from news_agent.ingestion.revision_order import stale_rss_revision

        if await stale_rss_revision(
            session, source, url=url, title=title, body=text, published_at=published_at,
            metadata=metadata, now=now, prior=prior,
        ):
            return prior
    if prior is not None and prior.metadata_json.get("historical_partial"):
        imported_digest = content_hash(
            title,
            text,
            str(published_at),
            json.dumps(
                {**safe_metadata, "historical_partial": True, "partial_history": True},
                sort_keys=True,
                default=str,
            ),
        )
        if prior.fingerprint == imported_digest:
            return prior
    # Derive this locally, outside the revision fingerprint. Older observations
    # must remain idempotent when a provider repeats an unchanged item.
    if len(text) >= 8000:
        safe_metadata["copy_key"] = exact_content_key(title, text)
    for key in ("original_url", "original_provider_key"):
        if metadata.get(key):
            safe_metadata[key] = metadata[key]
    observation = MarketObservation(
        source_id=source.id,
        source_identity=identity,
        provider_key=provider_key,
        revision=prior.revision + 1 if prior else 1,
        fingerprint=digest,
        article_id=article.id if article else None,
        article_revision=article.revision if article else 1,
        title=title,
        url=url,
        excerpt=text[:8000] or None,
        published_at=published_at,
        updated_at=datetime.fromisoformat(metadata["updated_parsed"])
        if metadata.get("updated_parsed")
        else None,
        observed_at=now,
        origin=urlsplit(url).hostname or "",
        public=True,
        eligible=(
            eligible
            and not historical
            and not stale
            and published_at is not None
            and published_at <= now
        ),
        metadata_json=safe_metadata,
    )
    session.add(observation)
    await session.flush()
    if (
        story_batch is not None and not historical and prior is None
        and not safe_metadata.get("withdrawn")
        and (
            source.provider == "gdelt_gal"
            or (
                source.provider == "rss" and (source.config or {}).get("discovery_enabled") is True
                and published_at is not None and published_at <= now
            )
        )
    ):
        story_batch.append(observation)
    if not eligible or historical:
        return observation
    previous_event = None
    if prior is not None:
        previous_event = await session.scalar(
            select(EventRevision)
            .join(EventEvidence)
            .where(
                EventEvidence.observation_id == prior.id,
            )
            .order_by(EventRevision.revision.desc())
            .limit(1)
        )
    if previous_event:
        key = previous_event.event_key
    elif article is not None and article.feed_item_id:
        key = content_hash("www.census.gov", article.feed_item_id)
    else:
        key = event_key(metadata, url, title, text)
    await _lock(session, "event:" + key)
    current = await session.scalar(
        select(EventRevision)
        .where(
            EventRevision.event_key == key,
        )
        .order_by(EventRevision.revision.desc())
        .limit(1)
    )
    # A mirror with no classification must not reset a filing or earnings
    # classification to generic news and produce a different scoring request.
    fallback_type = current.event_type if current and prior is None else "news"
    event = EventRevision(
        event_key=key,
        revision=current.revision + 1 if current else 1,
        event_type=str(metadata.get("event_type") or metadata.get("filing_form") or fallback_type),
        known_at=now,
        status=EventStatus.WITHDRAWN if metadata.get("withdrawn") else EventStatus.ACTIVE,
        prior_revision_id=current.id if current else None,
        payload={
            "change": "corrected" if prior else "corroborated" if current else "new",
            "historical_partial": historical,
        },
    )
    session.add(event)
    await session.flush()
    session.add(
        EventEvidence(
            event_revision_id=event.id,
            observation_id=observation.id,
            relationship="supports",
            passage=text[:8000] or title,
        )
    )
    if current:
        previous_evidence = list(
            await session.scalars(
                select(EventEvidence).where(
                    EventEvidence.event_revision_id == current.id,
                )
            )
        )
        for evidence in previous_evidence:
            session.add(
                EventEvidence(
                    event_revision_id=event.id,
                    observation_id=evidence.observation_id,
                    relationship="superseded"
                    if prior and evidence.observation_id == prior.id
                    else evidence.relationship,
                    passage=evidence.passage,
                )
            )
    # Dated membership prevents an alias added tomorrow from changing today's links.
    from news_agent.v2.feed_catalog import ISSUER_FEEDS, issuer_release_url, issuer_source_ticker
    from news_agent.v2.pool import headline_mentions
    from news_agent.v2.registry import Company, capture_members

    linked = set()
    symbols = safe_metadata.get("tickers", [])
    if not isinstance(symbols, list):
        symbols = []
    if current:
        for link in await session.scalars(
            select(EventIssuer).where(EventIssuer.event_revision_id == current.id)
        ):
            if prior and link.observation_id == prior.id:
                continue
            linked.add(link.issuer_id)
            session.add(
                EventIssuer(
                    event_revision_id=event.id,
                    issuer_id=link.issuer_id,
                    observation_id=link.observation_id,
                    relationship=link.relationship,
                )
            )
    members = []
    if not historical:
        # A collection transaction resolves all of its articles against one dated roster.
        if "capture_members" not in session.info:
            session.info["capture_members"] = await capture_members(session, now)
        members = session.info["capture_members"]

    issuer_ticker = issuer_source_ticker(source)
    publication_identities = set()
    if issuer_ticker and published_at is not None:
        # Activation cannot retroactively attach a pre-roster release or its corrections.
        publication_identities = {
            (member.issuer_id, ticker)
            for member in await capture_members(session, published_at)
            for ticker in [member.ticker, *member.aliases]
        }
    content = title + " " + text
    for member in members:
        relationship = "direct"
        if source.provider == "issuer_rss":
            matched = bool(
                issuer_ticker
                and member.issuer_id == ISSUER_FEEDS[issuer_ticker][2]
                and (member.issuer_id, issuer_ticker) in publication_identities
                and issuer_ticker in [member.ticker, *member.aliases]
                and safe_metadata.get("issuer_id") == member.issuer_id
                and safe_metadata.get("issuer_ticker") == issuer_ticker
                and issuer_release_url(issuer_ticker, url)
            )
        else:
            name = member.name.strip()
            matched = len(name) > 2 and re.search(
                r"(?<!\w)" + re.escape(name) + r"(?!\w)", content, re.IGNORECASE
            )
            matched = matched or any(
                re.search(r"(?<!\w)\$" + re.escape(ticker) + r"(?!\w)", content)
                or ticker in symbols
                for ticker in [member.ticker, *member.aliases]
            )
            if not matched and isinstance(member, Company):
                # A brand in a headline is a search hint, never direct issuer evidence.
                matched = headline_mentions(member, title)
                relationship = "mention"
        if matched and member.issuer_id not in linked:
            session.add(
                EventIssuer(
                    event_revision_id=event.id,
                    issuer_id=member.issuer_id,
                    observation_id=observation.id,
                    relationship=relationship,
                )
            )
    await session.flush()
    return observation


async def capture_article(session, article: Article, source: Source, **kwargs):
    if article.source_verified is not True or article.source_id != source.id:
        return None
    return await capture_item(
        session,
        source,
        url=article.url,
        title=article.title,
        text=article.extracted_text or "",
        published_at=article.published_at,
        metadata=dict(article.provider_metadata or {}),
        article=article,
        **kwargs,
    )


async def backfill_batch(session, *, limit: int = 250, embedding_model: str | None = None) -> dict:
    if not 1 <= limit <= 1000:
        raise ValueError("batch size must be between 1 and 1000")
    await _lock(session, "backfill:articles")
    cursor = await session.get(SourceCursor, "backfill:articles")
    if cursor is None:
        cursor = SourceCursor(
            source_identity="backfill:articles",
            cursor={
                "high_water": await session.scalar(select(func.max(Article.id))) or 0,
                "last_id": 0,
            },
        )
        session.add(cursor)
    progress = dict(cursor.cursor)
    articles = list(
        await session.scalars(
            select(Article)
            .where(
                Article.id > progress["last_id"],
                Article.id <= progress["high_water"],
            )
            .order_by(Article.id)
            .limit(limit)
        )
    )
    vectors = {}
    if embedding_model and articles:
        from news_agent.v2.discovery import valid_embedding

        revisions = {article.id: article.revision for article in articles}
        embeddings = await session.scalars(
            distinct_on(select(ArticleEmbedding), ArticleEmbedding.article_id)
            .where(
                ArticleEmbedding.article_id.in_(revisions),
                ArticleEmbedding.embedding_model == embedding_model,
            )
            .order_by(ArticleEmbedding.article_id, ArticleEmbedding.id.desc())
        )
        for row in embeddings:
            if (
                row.article_id not in vectors
                and (row.chunk_metadata or {}).get("article_revision") == revisions[row.article_id]
                and valid_embedding(row.embedding)
            ):
                vectors[row.article_id] = row.embedding
    saved = skipped = reused_vectors = 0
    for article in articles:
        source = await session.get(Source, article.source_id) if article.source_id else None
        observation = (
            await capture_article(session, article, source, historical=True) if source else None
        )
        if observation:
            saved += 1
            if (
                observation.embedding is None
                and article.id in vectors
                and observation.article_revision == article.revision
            ):
                observation.embedding = vectors[article.id]
                observation.embedding_model = embedding_model
                observation.metadata_json = {
                    **observation.metadata_json,
                    "embedding_at": datetime.now(UTC).isoformat(),
                }
                reused_vectors += 1
        else:
            skipped += 1
        progress["last_id"] = article.id
    progress["complete"] = len(articles) < limit or progress["last_id"] >= progress["high_water"]
    cursor.cursor, cursor.updated_at = progress, datetime.now(UTC)
    await session.flush()
    return {**progress, "saved": saved, "skipped": skipped, "reused_vectors": reused_vectors}


async def _main(batch_size: int):
    from news_agent.settings import get_settings
    from news_agent.storage.database import create_session_factory

    settings = get_settings()
    if not settings.change_capture_enabled:
        raise SystemExit("Enable change capture after the additive schema migration first")
    factory = create_session_factory(settings)
    try:
        async with factory() as session:
            result = await backfill_batch(
                session, limit=batch_size, embedding_model=settings.embedding_model
            )
            await session.commit()
        print(result)
    finally:
        await factory.kw["bind"].dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=250)
    asyncio.run(_main(parser.parse_args().batch_size))


async def mark_captured(session, source_id: int, *, through: datetime | None = None) -> None:
    """Commit the ingestion watermark with the observations, never before them."""
    identity = f"capture:source:{source_id}"
    await _lock(session, identity)
    cursor = await session.get(SourceCursor, identity)
    if cursor is None:
        cursor = SourceCursor(source_identity=identity)
        session.add(cursor)
    now = datetime.now(UTC)
    cursor.cursor = {"last_success_at": (through or now).isoformat()}
    cursor.updated_at = now


async def capture_uncertain(
    session, source, *, decision, settings, counts: dict, url, title, text, published_at, metadata,
    story_batch: list[MarketObservation] | None = None,
) -> None:
    """Keep at most five opt-in uncertain items per source and collection run."""
    if (
        not getattr(settings, "change_capture_enabled", False)
        or (
            getattr(settings, "theme_discovery_mode", "off") not in {"observe", "publish"}
            and getattr(settings, "discovery_mode", "off") not in {"capture", "shadow", "private"}
        )
        or decision.method != "deterministic_uncertain"
        or source is None
        or (source.config or {}).get("discovery_enabled") is not True
        or counts.get(source.id, 0) >= 5
    ):
        return
    row = await capture_item(
        session,
        source,
        url=url,
        title=title,
        text=text,
        published_at=published_at,
        metadata=metadata,
        eligible=False,
        story_batch=story_batch,
    )
    if row:
        counts[source.id] = counts.get(source.id, 0) + 1
