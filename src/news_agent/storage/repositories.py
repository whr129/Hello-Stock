from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import SupportsFloat, SupportsIndex
from uuid import UUID as PythonUUID

from sqlalchemy import BigInteger, and_, case, cast, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from news_agent.ingestion.feeds import is_census_feed, valid_indicator
from news_agent.ingestion.polling import record_poll
from news_agent.research.analysis import MentionRow, independent_mentions
from news_agent.research.source_health import update_source_health_metrics
from news_agent.settings import Settings
from news_agent.storage.models import (
    Article,
    ArticleEmbedding,
    ConversationEvent,
    JobRun,
    LongTermMemory,
    MarketEntity,
    MarketMention,
    MarketSignalSnapshot,
    MarketSnapshot,
    MarketThemeMemory,
    MemoryConsolidationJob,
    MemoryEmbedding,
    MemoryType,
    RuntimeAlert,
    RuntimeError,
    RuntimePollHour,
    RuntimeRun,
    RuntimeStep,
    ShortTermSession,
    Source,
    Summary,
    SummaryEmbedding,
    User,
)


@dataclass(frozen=True)
class MentionAggregate:
    ticker: str | None
    theme: str | None
    mention_count: int
    source_count: int
    average_trust: float
    latest_seen_at: datetime | None
    evidence: list[dict[str, object]]


def build_source_locator(provider: str, external_account: str) -> str:
    normalized_provider = provider.strip().lower()
    normalized_account = external_account.strip()
    if normalized_provider == "rss":
        return normalized_account
    return f"{normalized_provider}://{normalized_account}"


def _isoformat(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _mention_evidence_payload(
    mention: MarketMention,
    article: Article | None,
    source: Source | None,
) -> dict[str, object]:
    article_url = article.url if article else None
    source_config = dict(source.config or {}) if source else {}
    source_health = dict(source_config.get("source_health") or {})
    return {
        "article_id": mention.article_id,
        "summary_id": mention.summary_id,
        "source_id": mention.source_id,
        **_article_source_evidence_fields(article, source),
        "link_status": "unchecked" if article_url else "missing",
        "link_checked_at": None,
        "source_health_score": source_health.get("score"),
        "evidence_cluster_id": _evidence_cluster_id(article, source),
        "evidence_reason": _evidence_reason(mention, article, source),
        "text": mention.evidence_text or "",
        "evidence_text": mention.evidence_text or "",
        "source_family": mention.source_family,
        "trust_score": mention.trust_score,
        "created_at": _isoformat(mention.created_at),
    }


def _article_source_evidence_fields(
    article: Article | None,
    source: Source | None,
) -> dict[str, object]:
    return {
        "article_title": article.title if article else None,
        "article_url": article.url if article else None,
        "published_at": _isoformat(article.published_at if article else None),
        "article_created_at": _isoformat(article.created_at if article else None),
        "source_name": source.name if source else None,
        "source_provider": source.provider if source else None,
    }


def _evidence_cluster_id(article: Article | None, source: Source | None) -> str | None:
    if article is None:
        return None
    source_family = source.provider if source else article.category
    normalized_title = " ".join((article.title or "").lower().split())[:80]
    return f"{source_family or 'source'}:{normalized_title}"


def _evidence_reason(
    mention: MarketMention,
    article: Article | None,
    source: Source | None,
) -> str:
    source_label = source.name if source else mention.source_family
    title = article.title if article else "stored evidence"
    return (
        f"{source_label} is the stored source for "
        f"{mention.ticker or mention.theme or 'this signal'} via {title}."
    )


def _select_preferred_signal_snapshots(
    snapshots: list[MarketSignalSnapshot],
    *,
    limit: int,
) -> list[MarketSignalSnapshot]:
    latest_by_signal: dict[tuple[str | None, str | None], MarketSignalSnapshot] = {}
    for snapshot in snapshots:
        key = (snapshot.ticker, snapshot.theme)
        current = latest_by_signal.get(key)
        if current is None or _snapshot_preference(snapshot) > _snapshot_preference(current):
            latest_by_signal[key] = snapshot
    return sorted(
        latest_by_signal.values(),
        key=lambda snapshot: _snapshot_preference(snapshot),
        reverse=True,
    )[:limit]


def _snapshot_preference(snapshot: MarketSignalSnapshot) -> tuple[int, datetime, float]:
    return (
        1 if _has_linked_evidence(snapshot) else 0,
        snapshot.created_at or datetime.min.replace(tzinfo=UTC),
        float(snapshot.total_score or 0.0),
    )


def _has_linked_evidence(snapshot: MarketSignalSnapshot) -> bool:
    return any(
        isinstance(item, dict) and bool(item.get("article_url"))
        for item in snapshot.evidence or []
    )


class UserRepository:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def get_or_create_user(self, telegram_user_id: int) -> User:
        result = await self.session.execute(
            select(User).where(User.telegram_user_id == telegram_user_id)
        )
        user = result.scalar_one_or_none()
        if user:
            return user

        user = User(
            telegram_user_id=telegram_user_id,
        )
        self.session.add(user)
        await self.session.flush()
        return user

    async def update_memory_cursor(self, user_id: int, event_id: int) -> None:
        await self.session.execute(
            update(User)
            .where(User.id == user_id)
            .values(memory_cursor_event_id=event_id)
        )
        await self.session.flush()


class SourceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_enabled(self, user_id: int | None = None) -> list[Source]:
        result = await self.session.execute(
            select(Source)
            .where(Source.enabled.is_(True))
            .where((Source.owner_user_id.is_(None)) | (Source.owner_user_id == user_id))
            .order_by(Source.name)
        )
        return list(result.scalars())

    async def list_all_enabled(self) -> list[Source]:
        result = await self.session.execute(
            select(Source).where(Source.enabled.is_(True)).order_by(Source.name)
        )
        return list(result.scalars())

    async def list_all(self) -> list[Source]:
        result = await self.session.execute(select(Source).order_by(Source.name))
        return list(result.scalars())

    async def get_by_id(self, source_id: int, *, lock: bool = False) -> Source | None:
        query = select(Source).where(Source.id == source_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def add_source(
        self,
        *,
        name: str,
        provider: str,
        external_account: str,
        category: str = "general",
        owner_user_id: int | None = None,
        config: dict | None = None,
        field_mapping: dict | None = None,
        fetch_mode: str | None = None,
        trust_score: float | None = None,
        reactivate: bool = True,
    ) -> Source:
        normalized_provider = provider.strip().lower()
        normalized_account = external_account.strip()
        locator = build_source_locator(normalized_provider, normalized_account)
        existing = await self.session.execute(select(Source).where(Source.url == locator))
        source = existing.scalar_one_or_none()
        if source:
            if reactivate:
                source.enabled = True
                source.config = {
                    key: value for key, value in dict(source.config or {}).items()
                    if key not in {"unauthorized_failures", "quarantined_http_status"}
                }
            source.provider = normalized_provider
            source.external_account = normalized_account
            if config:
                source.config = {**dict(source.config or {}), **config}
            if field_mapping:
                source.field_mapping = {**dict(source.field_mapping or {}), **field_mapping}
            if fetch_mode is not None:
                source.fetch_mode = fetch_mode
            if trust_score is not None:
                source.trust_score = trust_score
            await self.session.flush()
            return source

        await self.session.execute(
            insert(Source).values(
                name=name,
                url=locator,
                provider=normalized_provider,
                external_account=normalized_account,
                config=dict(config or {}),
                field_mapping=dict(field_mapping or {}),
                fetch_mode=fetch_mode or ("rss" if normalized_provider == "rss" else None),
                category=category,
                owner_user_id=owner_user_id,
                trust_score=trust_score if trust_score is not None else 0.5,
            ).on_conflict_do_nothing(index_elements=["url"])
        )
        return (
            await self.session.execute(select(Source).where(Source.url == locator))
        ).scalar_one()

    async def disable_source(self, source_id: int, owner_user_id: int) -> bool:
        result = await self.session.execute(
            update(Source)
            .where(Source.id == source_id)
            .where((Source.owner_user_id == owner_user_id) | (Source.owner_user_id.is_(None)))
            .values(enabled=False)
            .returning(Source.id)
        )
        await self.session.flush()
        return result.scalar_one_or_none() is not None

    async def update_config_field(self, source_id: int, key: str, value: object) -> Source | None:
        source = await self.get_by_id(source_id)
        if source is None:
            return None
        config = dict(source.config or {})
        config[key] = value
        source.config = config
        await self.session.flush()
        return source

    async def update_field_mapping(self, source_id: int, key: str, value: str) -> Source | None:
        source = await self.get_by_id(source_id)
        if source is None:
            return None
        field_mapping = dict(source.field_mapping or {})
        field_mapping[key] = value
        source.field_mapping = field_mapping
        await self.session.flush()
        return source

    async def mark_fetch_result(
        self,
        source_id: int,
        *,
        fetched_at: datetime,
        success: bool,
        error: str | None = None,
        http_status: int | None = None,
        disable_unauthorized: bool = False,
        duration_ms: int = 0,
        retry_at: datetime | None = None,
    ) -> None:
        source = await self.get_by_id(source_id, lock=True)
        if source is None:
            return
        if http_status is not None:
            error = f"http_{http_status}"
        elif error not in {
            "network", "timeout", "invalid_feed", "provider_failed", "conflicting_entries",
        }:
            error = "provider_failed"
        if not record_poll(
            source, "bulk", fetched_at, duration_ms=duration_ms,
            error=None if success else error, retry_at=retry_at,
        ):
            return
        source.last_fetched_at = fetched_at
        if success:
            source.last_success_at = fetched_at
            source.last_error = None
        else:
            source.last_error = error
            source.config = update_source_health_metrics(
                dict(source.config or {}),
                failed=1,
                checked_at=fetched_at,
            )
        config = dict(source.config or {})
        if http_status is not None:
            config["last_http_status"] = http_status
        if not success and http_status == 401:
            config["unauthorized_failures"] = int(config.get("unauthorized_failures", 0)) + 1
            if disable_unauthorized and config["unauthorized_failures"] >= 2:
                source.enabled = False
                config["quarantined_http_status"] = 401
        else:
            config.pop("unauthorized_failures", None)
        source.config = config
        await self.session.flush()

    async def record_source_quality(
        self,
        source_id: int,
        *,
        fetched: int = 0,
        accepted: int = 0,
        rejected: int = 0,
        saved: int = 0,
        duplicates: int = 0,
        link_checked: int = 0,
        link_available: int = 0,
    ) -> None:
        source = await self.get_by_id(source_id, lock=True)
        if source is None:
            return
        source.config = update_source_health_metrics(
            dict(source.config or {}),
            fetched=fetched,
            accepted=accepted,
            rejected=rejected,
            saved=saved,
            duplicates=duplicates,
            link_checked=link_checked,
            link_available=link_available,
        )
        await self.session.flush()

    async def ensure_default_sources(
        self,
        defaults: Sequence[dict[str, object]] | None = None,
    ) -> list[Source]:
        sources: list[Source] = []
        for item in defaults or []:
            provider = str(item.get("provider") or "").strip().lower()
            external_account = str(
                item.get("external_account") or item.get("url") or item.get("feed_url") or ""
            ).strip()
            name = str(item.get("name") or external_account).strip()
            if not provider or not external_account or not name:
                continue
            raw_config = item.get("config") or {}
            if not isinstance(raw_config, (Mapping, Iterable)):
                raise TypeError("default source config must be a mapping or iterable of pairs")
            config = dict(raw_config)
            trust_score = item.get("trust_score") or 0.5
            if not isinstance(
                trust_score, (str, bytes, bytearray, memoryview, SupportsFloat, SupportsIndex)
            ):
                raise TypeError("default source trust_score must be numeric")
            if provider in {"rss", "twitter", "newsletter"} and "feed_url" not in config:
                config["feed_url"] = str(item.get("feed_url") or external_account)
            sources.append(
                await self.add_source(
                    name=name,
                    provider=provider,
                    external_account=external_account,
                    category=str(item.get("category") or "markets"),
                    config=config,
                    fetch_mode=str(
                        item.get("fetch_mode")
                        or ("rss" if provider in {"rss", "twitter", "newsletter"} else provider)
                    ),
                    trust_score=float(trust_score),
                    reactivate=False,
                )
            )
        return sources


class ArticleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def semantic_search(
        self,
        *,
        query_embedding: list[float],
        limit: int = 5,
        ticker: str | None = None,
    ) -> list[Article]:
        statement = (
            select(Article)
            .join(ArticleEmbedding, ArticleEmbedding.article_id == Article.id)
            .where(Article.source_verified.is_(True))
            .order_by(ArticleEmbedding.embedding.cosine_distance(query_embedding))
            .limit(limit)
        )
        if ticker:
            statement = statement.where(Article.related_tickers.any(ticker.upper()))
        result = await self.session.execute(statement)
        return list(result.scalars().unique())

    async def upsert_article(
        self,
        *,
        source_id: int | None,
        url: str,
        title: str,
        content_hash: str,
        category: str,
        published_at: datetime | None = None,
        extracted_text: str | None = None,
        author: str | None = None,
        related_tickers: Sequence[str] | None = None,
        provider_metadata: dict | None = None,
    ) -> tuple[Article, bool]:
        feed_item_id = None
        if source_id is not None and url.startswith("https://www.census.gov/"):
            source = await self.session.get(Source, source_id)
            if source is not None and is_census_feed(source):
                feed_item_id = (provider_metadata or {}).get("provider_key")
                if not valid_indicator(url, feed_item_id):
                    raise ValueError("Missing or invalid Census indicator ID")
        inserted_id = (
            await self.session.execute(
                insert(Article).values(
                    source_id=source_id, url=url, feed_item_id=feed_item_id,
                    title=title, author=author,
                    source_verified=True,
                    published_at=published_at, content_hash=content_hash, category=category,
                    extracted_text=extracted_text,
                    related_tickers=[ticker.upper() for ticker in related_tickers or []],
                    provider_metadata=dict(provider_metadata or {}),
                ).on_conflict_do_nothing(
                    constraint="uq_articles_url_source_item"
                ).returning(Article.id)
            )
        ).scalar_one_or_none()
        article = (
            await self.session.execute(
                select(Article).where(
                    Article.url == url,
                    Article.source_id == source_id,
                    Article.feed_item_id == feed_item_id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        if inserted_id is not None:
            return article, True
        content_changed = (
            article.title != title or article.content_hash != content_hash
            or (extracted_text is not None and article.extracted_text != extracted_text)
        )
        timestamp_changed = published_at is not None and article.published_at != published_at
        # Before source-scoped storage a different feed could have supplied
        # any of these fields. Rebuild from one poll and invalidate old citations.
        reobserve = not article.source_verified
        metadata = {} if reobserve else dict(article.provider_metadata or {})
        metadata.update(provider_metadata or {})
        # A new tracking label alone must not count as a new article or trigger analysis.
        if not content_changed and not reobserve:
            for key in ("original_url", "original_provider_key"):
                if key in (article.provider_metadata or {}):
                    metadata[key] = article.provider_metadata[key]
                else:
                    metadata.pop(key, None)
        if content_changed:
            metadata.pop("publication_time_recovered", None)
        elif (timestamp_changed and article.published_at is None) or (
            reobserve and (article.provider_metadata or {}).get("publication_time_recovered")
        ):
            metadata["publication_time_recovered"] = True
        metadata_changed = metadata != (article.provider_metadata or {})
        if not (content_changed or timestamp_changed or reobserve or metadata_changed):
            return article, False
        if article.source_verified and (content_changed or metadata_changed):
            from news_agent.ingestion.revision_order import stale_rss_revision

            if await stale_rss_revision(
                self.session, await self.session.get(Source, source_id) if source_id else None,
                url=url, title=title, body=extracted_text or "", published_at=published_at,
                metadata=provider_metadata or {}, now=datetime.now(UTC),
                stored_publication=article.published_at,
                stored_metadata=article.provider_metadata,
            ):
                return article, False
        article.provider_metadata = metadata
        if content_changed or timestamp_changed or reobserve:
            article.source_verified = True
            article.title = title
            article.content_hash = content_hash
            if extracted_text is not None or reobserve:
                article.extracted_text = extracted_text
            # A new revision cannot inherit a publication time from prior content.
            article.published_at = published_at
            if author is not None or reobserve:
                article.author = author
            article.category = category
            if related_tickers is not None or reobserve:
                article.related_tickers = sorted({t.upper() for t in related_tickers or ()})
            article.revision += 1
            article.updated_at = datetime.now(UTC)
            # Embeddings can be regenerated; summaries/mentions remain historical evidence.
            await self.session.execute(delete(ArticleEmbedding).where(
                ArticleEmbedding.article_id == article.id
            ))
            summary_ids = select(Summary.id).where(Summary.article_id == article.id)
            await self.session.execute(delete(SummaryEmbedding).where(
                SummaryEmbedding.summary_id.in_(summary_ids)
            ))
        await self.session.flush()
        return article, True

    async def list_without_embeddings(self, limit: int = 20) -> list[Article]:
        embedded = select(ArticleEmbedding.article_id)
        result = await self.session.execute(
            select(Article).where(Article.source_verified.is_(True), Article.id.not_in(embedded))
            .order_by(Article.created_at, Article.id).limit(limit)
        )
        return list(result.scalars())

    async def list_without_summaries(self, limit: int = 20) -> list[Article]:
        summarized = select(Summary.id).where(
            Summary.article_id == Article.id, Summary.article_revision == Article.revision
        ).exists()
        result = await self.session.execute(
            select(Article).where(Article.source_verified.is_(True), ~summarized)
            .order_by(Article.updated_at.desc(), Article.id).limit(limit)
        )
        return list(result.scalars())

    async def delete_created_before(self, cutoff: datetime) -> int:
        summarized = select(Summary.article_id).where(Summary.article_id.is_not(None))
        mentioned = select(MarketMention.article_id).where(MarketMention.article_id.is_not(None))
        result = await self.session.execute(
            delete(Article)
            .where(Article.created_at < cutoff)
            .where(Article.id.not_in(summarized))
            .where(Article.id.not_in(mentioned))
            .returning(Article.id)
        )
        await self.session.flush()
        rows = result.scalars().all()
        return len(rows)


class MarketRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save_snapshot(
        self,
        symbol: str,
        price: float | None,
        percent_change: float | None,
        indicators: dict,
        timeframe: str = "1d",
    ) -> MarketSnapshot:
        snapshot = MarketSnapshot(
            symbol=symbol.upper(),
            price=price,
            percent_change=percent_change,
            indicators=indicators,
            timeframe=timeframe,
        )
        self.session.add(snapshot)
        await self.session.flush()
        return snapshot

    async def delete_captured_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(MarketSnapshot)
            .where(MarketSnapshot.captured_at < cutoff)
            .returning(MarketSnapshot.id)
        )
        await self.session.flush()
        rows = result.scalars().all()
        return len(rows)


class MarketEntityRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_active(self) -> list[MarketEntity]:
        result = await self.session.execute(
            select(MarketEntity).where(MarketEntity.active.is_(True)).order_by(MarketEntity.ticker)
        )
        return list(result.scalars())


class MarketMentionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save(self, mention: MarketMention) -> MarketMention:
        if mention.article_id is not None:
            result = await self.session.execute(
                select(MarketMention).where(
                    MarketMention.article_id == mention.article_id,
                    MarketMention.article_revision == (mention.article_revision or 1),
                    MarketMention.ticker == mention.ticker,
                    MarketMention.theme == mention.theme,
                )
            )
            existing = result.scalar_one_or_none()
            if existing:
                return existing
        self.session.add(mention)
        await self.session.flush()
        return mention

    async def list_articles_for_extraction(
        self, *, limit: int = 50,
    ) -> list[tuple[Article, Source | None]]:
        processed = select(MarketMention.id).where(
            MarketMention.article_id == Article.id,
            MarketMention.article_revision == Article.revision,
        ).exists()
        result = await self.session.execute(
            select(Article, Source).outerjoin(Source, Source.id == Article.source_id)
            .where(Article.source_verified.is_(True), ~processed)
            .order_by(Article.updated_at.desc(), Article.id).limit(limit)
        )
        return list(result.all())

    async def list_summaries_for_extraction(
        self,
        *,
        limit: int = 50,
    ) -> list[tuple[Summary, Article | None, Source | None]]:
        processed = select(MarketMention.summary_id).where(MarketMention.summary_id.is_not(None))
        result = await self.session.execute(
            select(Summary, Article, Source)
            .outerjoin(Article, Article.id == Summary.article_id)
            .outerjoin(Source, Source.id == Article.source_id)
            .where(Summary.id.not_in(processed))
            .where(or_(Article.id.is_(None), Article.source_verified.is_(True)))
            .where(or_(Article.id.is_(None), Summary.article_revision == Article.revision))
            .order_by(Summary.created_at.desc())
            .limit(limit)
        )
        return list(result.all())

    async def _independent_rows(
        self, *, since: datetime, tickers_only: bool = False
    ) -> list[MentionRow]:
        statement = (
            select(MarketMention, Article, Source)
            .outerjoin(Article, Article.id == MarketMention.article_id)
            .outerjoin(Source, Source.id == MarketMention.source_id)
            .where(MarketMention.created_at >= since)
            .where(or_(Article.id.is_(None), Article.source_verified.is_(True)))
            .where(or_(Article.id.is_(None), MarketMention.article_revision == Article.revision))
        )
        if tickers_only:
            statement = statement.where(MarketMention.ticker.is_not(None))
        result = await self.session.execute(statement)
        return independent_mentions(result.all())

    async def aggregate(self, *, since: datetime) -> list[MentionAggregate]:
        grouped: dict[tuple[str | None, str | None], list[MarketMention]] = {}
        evidence_by_mention_id: dict[int, dict[str, object]] = {}
        for mention, article, source in await self._independent_rows(since=since):
            key = (mention.ticker, mention.theme)
            if key == (None, None):
                continue
            grouped.setdefault(key, []).append(mention)
            evidence_by_mention_id[mention.id] = _mention_evidence_payload(
                mention,
                article,
                source,
            )

        aggregates: list[MentionAggregate] = []
        for (ticker, theme), mentions in grouped.items():
            source_ids = {
                mention.source_id or mention.source_family
                for mention in mentions
                if mention.source_id or mention.source_family
            }
            evidence = [evidence_by_mention_id[mention.id] for mention in mentions[:5]]
            trust_values = [mention.trust_score for mention in mentions]
            aggregates.append(
                MentionAggregate(
                    ticker=ticker,
                    theme=theme,
                    mention_count=sum(mention.mention_count for mention in mentions),
                    source_count=len(source_ids),
                    average_trust=sum(trust_values) / max(len(trust_values), 1),
                    latest_seen_at=max((mention.created_at for mention in mentions), default=None),
                    evidence=evidence,
                )
            )
        return aggregates

    async def top_tickers(self, *, since: datetime, limit: int = 25) -> list[str]:
        counts: Counter[str] = Counter()
        for mention, _, _ in await self._independent_rows(since=since, tickers_only=True):
            if mention.ticker:
                counts[mention.ticker] += mention.mention_count
        return [ticker for ticker, _ in counts.most_common(limit)]

    async def delete_created_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(MarketMention)
            .where(MarketMention.created_at < cutoff)
            .returning(MarketMention.id)
        )
        await self.session.flush()
        return len(result.scalars().all())


class MarketSignalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save_snapshot(
        self,
        *,
        ticker: str | None,
        theme: str | None,
        window: str,
        component_scores: dict[str, float],
        total_score: float,
        evidence: list[dict[str, object]],
    ) -> MarketSignalSnapshot:
        snapshot = MarketSignalSnapshot(
            ticker=ticker.upper() if ticker else None,
            theme=theme,
            window=window,
            mention_velocity=component_scores.get("mention_velocity", 0.0),
            source_diversity=component_scores.get("source_diversity", 0.0),
            recency_score=component_scores.get("recency_score", 0.0),
            semantic_similarity=component_scores.get("semantic_similarity", 0.0),
            price_momentum=component_scores.get("price_momentum", 0.0),
            volume_signal=component_scores.get("volume_signal", 0.0),
            theme_persistence=component_scores.get("theme_persistence", 0.0),
            trust_score=component_scores.get("trust_score", 0.0),
            total_score=total_score,
            component_scores=component_scores,
            evidence=evidence,
        )
        self.session.add(snapshot)
        await self.session.flush()
        return snapshot

    async def fetch_top_candidates(
        self,
        *,
        window: str = "24h",
        limit: int = 5,
        since: datetime | None = None,
    ) -> list[MarketSignalSnapshot]:
        if since is None:
            since = datetime.now(UTC) - timedelta(days=1)
        result = await self.session.execute(
            select(MarketSignalSnapshot)
            .where(MarketSignalSnapshot.window == window)
            .where(MarketSignalSnapshot.created_at >= since)
            .order_by(
                MarketSignalSnapshot.created_at.desc(),
                MarketSignalSnapshot.total_score.desc(),
            )
            .limit(max(limit * 10, 50))
        )
        return _select_preferred_signal_snapshots(list(result.scalars()), limit=limit)

    async def fetch_signal_history(
        self,
        ticker: str,
        *,
        limit: int = 10,
    ) -> list[MarketSignalSnapshot]:
        result = await self.session.execute(
            select(MarketSignalSnapshot)
            .where(MarketSignalSnapshot.ticker == ticker.upper())
            .order_by(MarketSignalSnapshot.created_at.desc())
            .limit(max(limit * 10, 50))
        )
        return _select_preferred_signal_snapshots(list(result.scalars()), limit=limit)

    async def backfill_evidence_links(self, *, limit: int = 500) -> int:
        result = await self.session.execute(
            select(MarketSignalSnapshot)
            .order_by(MarketSignalSnapshot.created_at.desc())
            .limit(limit)
        )
        snapshots = list(result.scalars())
        article_ids = sorted(
            {
                int(item["article_id"])
                for snapshot in snapshots
                for item in snapshot.evidence or []
                if isinstance(item, dict)
                and item.get("article_id") is not None
                and not item.get("article_url")
            }
        )
        if not article_ids:
            return 0
        article_rows = await self.session.execute(
            select(Article, Source)
            .outerjoin(Source, Source.id == Article.source_id)
            .where(Article.source_verified.is_(True), Article.id.in_(article_ids))
        )
        article_context = {
            article.id: (article, source)
            for article, source in article_rows.all()
        }
        updated = 0
        for snapshot in snapshots:
            evidence = []
            changed = False
            for item in snapshot.evidence or []:
                if not isinstance(item, dict):
                    evidence.append(item)
                    continue
                enriched = dict(item)
                article_id = enriched.get("article_id")
                if article_id is not None and not enriched.get("article_url"):
                    article, source = article_context.get(int(article_id), (None, None))
                    if article:
                        enriched = {
                            **enriched,
                            **_article_source_evidence_fields(article, source),
                        }
                        changed = True
                evidence.append(enriched)
            if changed:
                snapshot.evidence = evidence
                updated += 1
        if updated:
            await self.session.flush()
        return updated

    async def update_snapshot_evidence(
        self,
        snapshot_id: int,
        evidence: list[dict[str, object]],
    ) -> bool:
        result = await self.session.execute(
            update(MarketSignalSnapshot)
            .where(MarketSignalSnapshot.id == snapshot_id)
            .values(evidence=evidence)
            .returning(MarketSignalSnapshot.id)
        )
        await self.session.flush()
        return result.scalar_one_or_none() is not None

    async def delete_created_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(MarketSignalSnapshot)
            .where(MarketSignalSnapshot.created_at < cutoff)
            .returning(MarketSignalSnapshot.id)
        )
        await self.session.flush()
        return len(result.scalars().all())


class MarketThemeMemoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_recent(self, *, limit: int = 10) -> list[MarketThemeMemory]:
        result = await self.session.execute(
            select(MarketThemeMemory)
            .order_by(MarketThemeMemory.last_seen_at.desc().nullslast())
            .limit(limit)
        )
        return list(result.scalars())


class SummaryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save_article_summary(
        self,
        *,
        article_id: int,
        text: str,
        model_name: str,
        model_provider: str = "openai",
        article_revision: int | None = None,
    ) -> Summary:
        if article_revision is None:
            article_revision = (await self.session.execute(
                select(Article.revision).where(Article.id == article_id)
            )).scalar_one_or_none() or 1
        summary = Summary(
            article_id=article_id,
            article_revision=article_revision,
            summary_type="article",
            text=text,
            model_provider=model_provider,
            model_name=model_name,
        )
        self.session.add(summary)
        await self.session.flush()
        return summary

    async def delete_created_before(self, cutoff: datetime) -> int:
        mentioned = select(MarketMention.summary_id).where(MarketMention.summary_id.is_not(None))
        result = await self.session.execute(
            delete(Summary)
            .where(Summary.created_at < cutoff)
            .where(Summary.id.not_in(mentioned))
            .returning(Summary.id)
        )
        await self.session.flush()
        rows = result.scalars().all()
        return len(rows)


class EmbeddingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save_article_embedding(
        self, article_id: int, embedding: list[float], embedding_model: str,
        *, expected_article_revision: int | None = None,
    ) -> ArticleEmbedding | None:
        revision = (await self.session.execute(
            select(Article.revision).where(Article.id == article_id).with_for_update()
        )).scalar_one_or_none()
        if revision is None or (expected_article_revision is not None
                                and revision != expected_article_revision):
            return None
        item = ArticleEmbedding(
            article_id=article_id, embedding=embedding, embedding_model=embedding_model,
            chunk_metadata={"article_revision": revision},
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def save_summary_embedding(
        self, summary_id: int, embedding: list[float], embedding_model: str,
        *, expected_article_revision: int | None = None,
    ) -> SummaryEmbedding | None:
        summary = await self.session.get(Summary, summary_id)
        if summary is None:
            return None
        if summary.article_id is not None:
            revision = (await self.session.execute(
                select(Article.revision).where(Article.id == summary.article_id).with_for_update()
            )).scalar_one_or_none()
            if revision != summary.article_revision or (
                expected_article_revision is not None and revision != expected_article_revision
            ):
                return None
        item = SummaryEmbedding(
            summary_id=summary_id, embedding=embedding, embedding_model=embedding_model,
            chunk_metadata={"article_revision": summary.article_revision},
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def save_memory_embedding(
        self, memory_id: int, embedding: list[float], embedding_model: str
    ) -> MemoryEmbedding:
        item = MemoryEmbedding(
            memory_id=memory_id,
            embedding=embedding,
            embedding_model=embedding_model,
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def replace_memory_embedding(
        self,
        memory_id: int,
        embedding: list[float],
        embedding_model: str,
    ) -> MemoryEmbedding:
        await self.session.execute(
            delete(MemoryEmbedding).where(MemoryEmbedding.memory_id == memory_id)
        )
        await self.session.flush()
        return await self.save_memory_embedding(memory_id, embedding, embedding_model)


class JobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def start(self, job_type: str) -> JobRun:
        job = JobRun(job_type=job_type, status="running")
        self.session.add(job)
        await self.session.flush()
        return job

    async def finish(self, job: JobRun, status: str, error_message: str | None = None) -> None:
        job.status = status
        job.error_message = error_message
        job.completed_at = datetime.now(UTC)
        await self.session.flush()

    async def has_running_job(self) -> bool:
        result = await self.session.execute(
            select(JobRun.id).where(JobRun.status == "running").limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def recover_stale_running_jobs(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            update(JobRun)
            .where(JobRun.status == "running")
            .where(JobRun.started_at < cutoff)
            .values(
                status="abandoned",
                error_message="Recovered stale running job",
                completed_at=datetime.now(UTC),
            )
            .returning(JobRun.id)
        )
        await self.session.flush()
        return len(result.scalars().all())

    async def delete_started_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(JobRun).where(JobRun.started_at < cutoff).returning(JobRun.id)
        )
        await self.session.flush()
        rows = result.scalars().all()
        return len(rows)


def _poll_counter() -> ColumnElement[bool]:
    return and_(
        RuntimeRun.trigger == "scheduler",
        RuntimeRun.status == "completed",
        RuntimeRun.completed_at.is_not(None),
        RuntimeRun.started_at <= RuntimeRun.completed_at,
        RuntimeRun.chat_id.is_(None),
        RuntimeRun.telegram_user_id.is_(None),
        RuntimeRun.run_metadata == {},
        or_(
            and_(RuntimeRun.workflow == "market_alert_deliver", RuntimeRun.summary == "0"),
            and_(
                RuntimeRun.workflow == "market_alert_assess",
                RuntimeRun.summary.op("~")(r"^\{'evidence': [0-9]{1,9}\}$"),
            ),
        ),
        *[
            ~select(model.id).where(model.run_id == RuntimeRun.id).exists()
            for model in (RuntimeStep, RuntimeAlert, RuntimeError)
        ],
    )


class RuntimeRunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def start(
        self,
        *,
        workflow: str,
        trigger: str | None = None,
        telegram_user_id: int | None = None,
        chat_id: int | None = None,
        metadata: dict | None = None,
    ) -> RuntimeRun:
        item = RuntimeRun(
            workflow=workflow,
            trigger=trigger,
            telegram_user_id=telegram_user_id,
            chat_id=chat_id,
            status="running",
            run_metadata=dict(metadata or {}),
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def finish(
        self,
        run_id: int,
        *,
        status: str,
        summary: str | None = None,
    ) -> RuntimeRun | None:
        # A commit can succeed even if the scheduler never receives the acknowledgement.
        return await self.session.scalar(
            update(RuntimeRun)
            .where(
                RuntimeRun.id == run_id,
                or_(
                    RuntimeRun.trigger.is_distinct_from("scheduler"),
                    and_(RuntimeRun.status == "running", RuntimeRun.completed_at.is_(None)),
                ),
            )
            .values(status=status, summary=summary, completed_at=datetime.now(UTC))
            .returning(RuntimeRun)
        )

    async def update_metadata(self, run_id: int, metadata: dict) -> RuntimeRun | None:
        result = await self.session.execute(select(RuntimeRun).where(RuntimeRun.id == run_id))
        item = result.scalar_one_or_none()
        if item is None:
            return None
        item.run_metadata = {**dict(item.run_metadata or {}), **metadata}
        await self.session.flush()
        return item

    async def get(self, run_id: int) -> RuntimeRun | None:
        result = await self.session.execute(select(RuntimeRun).where(RuntimeRun.id == run_id))
        return result.scalar_one_or_none()

    async def lock_daily_research_report(self) -> bool:
        # Transaction-scoped lock: overlapping scheduler processes must not both send.
        result = await self.session.execute(select(func.pg_try_advisory_xact_lock(0x4E415250)))
        return bool(result.scalar())

    async def get_daily_research_report(self, report_date: str) -> RuntimeRun | None:
        result = await self.session.execute(
            select(RuntimeRun)
            .where(
                RuntimeRun.workflow == "daily_research_report",
                RuntimeRun.trigger == report_date,
            )
            .order_by(RuntimeRun.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_recent(
        self,
        *,
        limit: int = 5,
        workflow: str | None = None,
        exclude_run_id: int | None = None,
    ) -> list[RuntimeRun]:
        stmt = select(RuntimeRun)
        if workflow:
            stmt = stmt.where(RuntimeRun.workflow == workflow)
        if exclude_run_id:
            stmt = stmt.where(RuntimeRun.id != exclude_run_id)
        stmt = stmt.order_by(RuntimeRun.started_at.desc()).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars())

    async def delete_started_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(RuntimeRun)
            .where(RuntimeRun.started_at < cutoff)
            .where(~func.coalesce(_poll_counter(), False))
            .where(
                (RuntimeRun.workflow != "daily_research_report")
                | (
                    (RuntimeRun.started_at < datetime.now(UTC) - timedelta(days=2))
                    & func.coalesce(
                        RuntimeRun.run_metadata["delivery_status"].as_string(), ""
                    ).not_in(("sending", "unknown"))
                )
            )
            .returning(RuntimeRun.id)
        )
        await self.session.flush()
        return len(result.scalars().all())

    async def compact_poll_counters(
        self, cutoff: datetime, rollup_cutoff: datetime, *, limit: int = 5000
    ) -> int:
        if any(t.tzinfo is None or t.utcoffset() is None for t in (cutoff, rollup_cutoff)):
            raise ValueError("Retention cutoffs require timezones")
        if rollup_cutoff > cutoff or not 1 <= limit <= 50000:
            raise ValueError("Rollup retention must cover detailed polls and batch must be bounded")
        locked = await self.session.scalar(select(func.pg_try_advisory_xact_lock(0x504F4C4C)))
        if not locked:
            return 0
        candidates = (
            select(RuntimeRun.id)
            .where(
                RuntimeRun.started_at < cutoff,
                RuntimeRun.completed_at < cutoff,
                _poll_counter(),
            )
            .order_by(RuntimeRun.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .cte("poll_candidates")
        )
        removed = (
            delete(RuntimeRun)
            .where(RuntimeRun.id.in_(select(candidates.c.id)))
            .returning(RuntimeRun.workflow, RuntimeRun.completed_at, RuntimeRun.summary)
            .cte("removed_polls")
        )
        hour = func.date_trunc("hour", removed.c.completed_at, "UTC")
        evidence = case(
            (
                removed.c.workflow == "market_alert_assess",
                cast(func.substring(removed.c.summary, "[0-9]+"), BigInteger),
            ),
            else_=0,
        )
        statement = insert(RuntimePollHour).from_select(
            ["hour", "workflow", "run_count", "evidence_count"],
            select(hour, removed.c.workflow, func.count(), func.sum(evidence))
            .group_by(hour, removed.c.workflow),
        )
        rollup = statement.on_conflict_do_update(
            index_elements=[RuntimePollHour.hour, RuntimePollHour.workflow],
            set_={
                "run_count": RuntimePollHour.run_count + statement.excluded.run_count,
                "evidence_count": (
                    RuntimePollHour.evidence_count + statement.excluded.evidence_count
                ),
            },
        ).cte("saved_poll_hours")
        # Rollup and deletion share one statement and the caller's transaction.
        count = await self.session.scalar(select(func.count()).select_from(removed).add_cte(rollup))
        await self.session.execute(
            delete(RuntimePollHour).where(
                RuntimePollHour.hour < rollup_cutoff.astimezone(UTC).replace(
                    minute=0, second=0, microsecond=0
                )
            )
        )
        return count


class RuntimeStepRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def start(
        self,
        *,
        run_id: int,
        workflow: str,
        step_name: str,
        step_type: str,
        parent_step_id: int | None = None,
        metadata: dict | None = None,
    ) -> RuntimeStep:
        item = RuntimeStep(
            run_id=run_id,
            workflow=workflow,
            step_name=step_name,
            step_type=step_type,
            parent_step_id=parent_step_id,
            status="running",
            step_metadata=dict(metadata or {}),
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def finish(
        self,
        step_id: int,
        *,
        status: str,
        error_message: str | None = None,
        metadata: dict | None = None,
    ) -> RuntimeStep | None:
        result = await self.session.execute(select(RuntimeStep).where(RuntimeStep.id == step_id))
        item = result.scalar_one_or_none()
        if item is None:
            return None
        item.status = status
        item.error_message = error_message
        item.completed_at = datetime.now(UTC)
        elapsed = (item.completed_at - item.started_at).total_seconds()
        item.duration_ms = max(int(elapsed * 1000), 0)
        if metadata:
            item.step_metadata = {**dict(item.step_metadata or {}), **metadata}
        await self.session.flush()
        return item

    async def list_for_run(self, run_id: int) -> list[RuntimeStep]:
        result = await self.session.execute(
            select(RuntimeStep).where(RuntimeStep.run_id == run_id).order_by(RuntimeStep.id)
        )
        return list(result.scalars())

    async def get_for_run(self, run_id: int, step_name: str) -> RuntimeStep | None:
        result = await self.session.execute(
            select(RuntimeStep)
            .where(RuntimeStep.run_id == run_id)
            .where(RuntimeStep.step_name == step_name)
            .order_by(RuntimeStep.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()


class RuntimeErrorRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        run_id: int,
        workflow: str,
        step_name: str,
        error_message: str,
        step_id: int | None = None,
        metadata: dict | None = None,
    ) -> RuntimeError:
        item = RuntimeError(
            run_id=run_id,
            step_id=step_id,
            workflow=workflow,
            step_name=step_name,
            error_message=error_message,
            error_metadata=dict(metadata or {}),
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def list_recent(self, *, limit: int = 10) -> list[RuntimeError]:
        result = await self.session.execute(
            select(RuntimeError).order_by(RuntimeError.created_at.desc()).limit(limit)
        )
        return list(result.scalars())

    async def list_for_run(self, run_id: int) -> list[RuntimeError]:
        result = await self.session.execute(
            select(RuntimeError)
            .where(RuntimeError.run_id == run_id)
            .order_by(RuntimeError.id)
        )
        return list(result.scalars())

    async def search_recent(self, query: str, *, limit: int = 10) -> list[RuntimeError]:
        pattern = f"%{query.lower()}%"
        result = await self.session.execute(
            select(RuntimeError)
            .where(RuntimeError.error_message.ilike(pattern))
            .order_by(RuntimeError.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars())


class RuntimeAlertRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        run_id: int,
        channel: str,
        status: str,
        message_text: str,
        target: str | None = None,
        error_id: int | None = None,
        delivered_at: datetime | None = None,
    ) -> RuntimeAlert:
        item = RuntimeAlert(
            run_id=run_id,
            error_id=error_id,
            channel=channel,
            status=status,
            message_text=message_text,
            target=target,
            delivered_at=delivered_at,
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def list_recent(self, *, limit: int = 10) -> list[RuntimeAlert]:
        result = await self.session.execute(
            select(RuntimeAlert).order_by(RuntimeAlert.created_at.desc()).limit(limit)
        )
        return list(result.scalars())


class ConversationEventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        user_id: int,
        chat_id: int,
        role: str,
        content: str,
        metadata: dict | None = None,
    ) -> ConversationEvent:
        item = ConversationEvent(
            user_id=user_id,
            chat_id=chat_id,
            role=role,
            content=content,
            event_metadata=dict(metadata or {}),
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def list_between_ids(
        self,
        *,
        user_id: int,
        start_event_id: int,
        end_event_id: int,
    ) -> list[ConversationEvent]:
        result = await self.session.execute(
            select(ConversationEvent)
            .where(ConversationEvent.user_id == user_id)
            .where(ConversationEvent.id >= start_event_id)
            .where(ConversationEvent.id <= end_event_id)
            .order_by(ConversationEvent.id)
        )
        return list(result.scalars())

    async def list_oldest_unprocessed_user_events(
        self,
        *,
        user_id: int,
        after_event_id: int,
        limit: int,
    ) -> list[ConversationEvent]:
        result = await self.session.execute(
            select(ConversationEvent)
            .where(ConversationEvent.user_id == user_id)
            .where(ConversationEvent.role == "user")
            .where(ConversationEvent.id > after_event_id)
            .order_by(ConversationEvent.id)
            .limit(limit)
        )
        return list(result.scalars())

    async def latest_user_chat_id(self) -> int | None:
        result = await self.session.execute(
            select(ConversationEvent.chat_id)
            .where(ConversationEvent.role == "user")
            .order_by(ConversationEvent.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def latest_event_id_for_user(self, user_id: int) -> int:
        result = await self.session.execute(
            select(func.max(ConversationEvent.id)).where(ConversationEvent.user_id == user_id)
        )
        return int(result.scalar_one() or 0)

    async def delete_created_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(ConversationEvent)
            .where(ConversationEvent.created_at < cutoff)
            .returning(ConversationEvent.id)
        )
        await self.session.flush()
        return len(result.scalars().all())


class MemoryConsolidationJobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def has_active_job(self, user_id: int) -> bool:
        result = await self.session.execute(
            select(MemoryConsolidationJob.id)
            .where(MemoryConsolidationJob.user_id == user_id)
            .where(MemoryConsolidationJob.status.in_(("pending", "running")))
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def create(
        self,
        *,
        user_id: int,
        source_start_event_id: int,
        source_end_event_id: int,
        message_count: int,
    ) -> MemoryConsolidationJob:
        item = MemoryConsolidationJob(
            user_id=user_id,
            source_start_event_id=source_start_event_id,
            source_end_event_id=source_end_event_id,
            message_count=message_count,
            status="pending",
        )
        self.session.add(item)
        await self.session.flush()
        return item

    async def get(self, job_id: int) -> MemoryConsolidationJob | None:
        result = await self.session.execute(
            select(MemoryConsolidationJob).where(MemoryConsolidationJob.id == job_id)
        )
        return result.scalar_one_or_none()

    async def list_pending(self, *, limit: int = 5) -> list[MemoryConsolidationJob]:
        result = await self.session.execute(
            select(MemoryConsolidationJob)
            .where(MemoryConsolidationJob.status == "pending")
            .order_by(MemoryConsolidationJob.created_at)
            .limit(limit)
        )
        return list(result.scalars())

    async def mark_running(self, job_id: int) -> MemoryConsolidationJob | None:
        result = await self.session.execute(
            select(MemoryConsolidationJob).where(MemoryConsolidationJob.id == job_id)
        )
        item = result.scalar_one_or_none()
        if item is None:
            return None
        item.status = "running"
        item.started_at = datetime.now(UTC)
        item.error_message = None
        await self.session.flush()
        return item

    async def mark_completed(self, job_id: int) -> MemoryConsolidationJob | None:
        result = await self.session.execute(
            select(MemoryConsolidationJob).where(MemoryConsolidationJob.id == job_id)
        )
        item = result.scalar_one_or_none()
        if item is None:
            return None
        item.status = "completed"
        item.completed_at = datetime.now(UTC)
        item.error_message = None
        await self.session.flush()
        return item

    async def mark_failed(
        self,
        job_id: int,
        *,
        error_message: str,
        max_retries: int,
    ) -> MemoryConsolidationJob | None:
        result = await self.session.execute(
            select(MemoryConsolidationJob).where(MemoryConsolidationJob.id == job_id)
        )
        item = result.scalar_one_or_none()
        if item is None:
            return None
        item.retry_count += 1
        item.error_message = error_message
        item.completed_at = datetime.now(UTC)
        item.status = "pending" if item.retry_count < max_retries else "failed"
        if item.status == "pending":
            item.started_at = None
        await self.session.flush()
        return item

    async def delete_for_user(self, user_id: int) -> int:
        result = await self.session.execute(
            delete(MemoryConsolidationJob)
            .where(MemoryConsolidationJob.user_id == user_id)
            .returning(MemoryConsolidationJob.id)
        )
        await self.session.flush()
        return len(result.scalars().all())


class MemoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_user(self, user_id: int) -> list[LongTermMemory]:
        result = await self.session.execute(
            select(LongTermMemory)
            .where(LongTermMemory.user_id == user_id)
            .where(LongTermMemory.status == "active")
            .order_by(LongTermMemory.updated_at.desc())
            .limit(20)
        )
        return list(result.scalars())

    async def semantic_search_for_user(
        self,
        *,
        user_id: int,
        query_embedding: list[float],
        limit: int = 5,
    ) -> list[LongTermMemory]:
        result = await self.session.execute(
            select(LongTermMemory)
            .join(MemoryEmbedding, MemoryEmbedding.memory_id == LongTermMemory.id)
            .where(LongTermMemory.user_id == user_id)
            .where(LongTermMemory.status == "active")
            .order_by(MemoryEmbedding.embedding.cosine_distance(query_embedding))
            .limit(limit)
        )
        return list(result.scalars())

    async def semantic_search_text(
        self,
        *,
        user_id: int,
        query_embedding: list[float],
        limit: int = 5,
    ) -> list[str]:
        rows = await self.semantic_search_for_user(
            user_id=user_id,
            query_embedding=query_embedding,
            limit=limit,
        )
        return [memory.memory_text for memory in rows]

    async def remember(
        self,
        user_id: int,
        text: str,
        memory_type: MemoryType = MemoryType.EXPLICIT,
        source: str = "user",
        confidence: float = 1.0,
        category: str = "general",
        source_job_id: int | None = None,
    ) -> LongTermMemory:
        memory = LongTermMemory(
            user_id=user_id,
            memory_text=text,
            memory_type=memory_type.value,
            category=category,
            status="active",
            source=source,
            confidence=confidence,
            source_job_id=source_job_id,
            last_seen_at=datetime.now(UTC),
        )
        self.session.add(memory)
        await self.session.flush()
        return memory

    async def get(self, memory_id: int) -> LongTermMemory | None:
        result = await self.session.execute(
            select(LongTermMemory).where(LongTermMemory.id == memory_id)
        )
        return result.scalar_one_or_none()

    async def update_memory(
        self,
        *,
        memory_id: int,
        text: str,
        category: str,
        confidence: float,
        source_job_id: int | None = None,
    ) -> LongTermMemory | None:
        memory = await self.get(memory_id)
        if memory is None:
            return None
        memory.memory_text = text
        memory.category = category
        memory.confidence = confidence
        memory.source_job_id = source_job_id
        memory.last_seen_at = datetime.now(UTC)
        memory.status = "active"
        await self.session.flush()
        return memory

    async def mark_seen(self, memory_id: int) -> LongTermMemory | None:
        memory = await self.get(memory_id)
        if memory is None:
            return None
        memory.last_seen_at = datetime.now(UTC)
        await self.session.flush()
        return memory

    async def reset_learned(self, user_id: int) -> None:
        await self.session.execute(
            delete(LongTermMemory).where(
                LongTermMemory.user_id == user_id,
                LongTermMemory.memory_type != MemoryType.EXPLICIT.value,
            )
        )
        await self.session.flush()

    async def nearest_for_user(
        self,
        *,
        user_id: int,
        memory_type: MemoryType | str,
        query_embedding: list[float],
        limit: int = 3,
    ) -> list[tuple[LongTermMemory, float]]:
        memory_type_value = (
            memory_type.value if isinstance(memory_type, MemoryType) else memory_type
        )
        result = await self.session.execute(
            select(
                LongTermMemory,
                MemoryEmbedding.embedding.cosine_distance(query_embedding).label("distance"),
            )
            .join(MemoryEmbedding, MemoryEmbedding.memory_id == LongTermMemory.id)
            .where(LongTermMemory.user_id == user_id)
            .where(LongTermMemory.memory_type == memory_type_value)
            .where(LongTermMemory.status == "active")
            .order_by("distance")
            .limit(limit)
        )
        rows = []
        for memory, distance in result.all():
            rows.append((memory, float(distance)))
        return rows

    async def forget(self, user_id: int, public_id: str) -> bool:
        try:
            memory_uuid = PythonUUID(public_id)
        except ValueError:
            return False

        result = await self.session.execute(
            delete(LongTermMemory)
            .where(LongTermMemory.user_id == user_id)
            .where(LongTermMemory.public_id == memory_uuid)
            .returning(LongTermMemory.id)
        )
        await self.session.flush()
        return result.scalar_one_or_none() is not None


class ShortTermSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_state(self, chat_id: int) -> dict:
        item = await self.session.get(ShortTermSession, chat_id)
        if item is None or item.expires_at <= datetime.now(UTC):
            return {}
        return dict(item.state or {})

    async def save_state(self, chat_id: int, state: dict, expires_at: datetime) -> None:
        item = await self.session.get(ShortTermSession, chat_id)
        if item is None:
            item = ShortTermSession(chat_id=chat_id, state=state, expires_at=expires_at)
            self.session.add(item)
        else:
            item.state = state
            item.expires_at = expires_at
        await self.session.flush()

    async def delete_expired_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(ShortTermSession)
            .where(ShortTermSession.expires_at < cutoff)
            .returning(ShortTermSession.chat_id)
        )
        await self.session.flush()
        return len(result.scalars().all())
