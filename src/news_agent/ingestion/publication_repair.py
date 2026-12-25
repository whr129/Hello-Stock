"""Preview or append historical publication corrections from four reviewed public feeds."""

import argparse
import asyncio
import json
from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import select

from news_agent.ingestion.feeds import BIS_FEEDS, H15_FEED
from news_agent.ingestion.polling import poll_paused
from news_agent.ingestion.providers import RSSIngestProvider
from news_agent.settings import get_settings
from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Article, Source
from news_agent.storage.repositories import ArticleRepository
from news_agent.v2.capture import capture_article, item_metadata


async def repair_publication_dates(factory, *, apply: bool = False, limit: int = 100) -> dict:
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    counts = dict.fromkeys(
        ("examined", "recoverable", "repaired", "unmatched", "failed_sources", "paused_sources"), 0
    )
    async with factory() as session:
        sources = list(await session.scalars(select(Source).where(
            Source.enabled.is_(True), Source.owner_user_id.is_(None), Source.provider == "rss",
            Source.url.in_(BIS_FEEDS | {H15_FEED}),
        ).order_by(Source.id)))
        session.expunge_all()
    for source in sources:
        effective_url = (
            (source.config or {}).get("feed_url") or source.external_account or source.url
        )
        if effective_url != source.url or counts["examined"] >= limit:
            continue
        if poll_paused(source, datetime.now(UTC)):
            counts["paused_sources"] += 1
            continue
        query = select(Article).where(
            Article.source_id == source.id, Article.published_at.is_(None),
            Article.source_verified.is_(True),
            Article.provider_metadata["publication_time_precision"].astext.is_(None),
        ).order_by(Article.id).limit(limit - counts["examined"])
        async with factory() as session:
            ids = list(await session.scalars(query.with_only_columns(Article.id)))
        if not ids:
            continue
        try:
            items = await asyncio.to_thread(RSSIngestProvider().fetch_items, source, 15)
        except Exception:
            counts["failed_sources"] += 1
            continue
        frequencies = Counter(item.url for item in items)
        by_url = {item.url: item for item in items if frequencies[item.url] == 1}
        async with factory.begin() as session:
            source_query = select(Source).where(Source.id == source.id)
            current = await session.scalar(
                source_query.with_for_update() if apply else source_query
            )
            if current is None or not current.enabled or current.owner_user_id is not None or (
                current.provider != source.provider or current.url != source.url
                or current.config != source.config or current.field_mapping != source.field_mapping
                or current.external_account != source.external_account
            ):
                continue
            if poll_paused(current, datetime.now(UTC)):
                counts["paused_sources"] += 1
                continue
            query = query.where(Article.id.in_(ids))
            articles = list(await session.scalars(query.with_for_update() if apply else query))
            for article in articles:
                counts["examined"] += 1
                item = by_url.get(article.url)
                if item is None or item.title != article.title or (
                    (item.body_text or "") != (article.extracted_text or "")
                ):
                    counts["unmatched"] += 1
                    continue
                metadata = {
                    key: value for key, value in item_metadata(item).items()
                    if key in {"publication_date", "publication_time_precision",
                               "publication_time_source", "published_raw"}
                }
                if current.url == H15_FEED:
                    verified = (
                        metadata.get("publication_time_source") == "dc:date"
                        and item.published_at is not None
                    )
                else:
                    verified = (
                        metadata.get("publication_time_source") == "cb:publicationDate"
                        and metadata.get("publication_date") is not None
                        and item.published_at is None
                    )
                if not verified:
                    counts["unmatched"] += 1
                    continue
                counts["recoverable"] += 1
                if not apply:
                    continue
                metadata["publication_time_recovered"] = True
                updated, changed = await ArticleRepository(session).upsert_article(
                    source_id=source.id, url=article.url, title=article.title,
                    content_hash=article.content_hash, category=article.category,
                    published_at=item.published_at, extracted_text=article.extracted_text,
                    provider_metadata=metadata,
                )
                if changed:
                    await capture_article(session, updated, current)
                    counts["repaired"] += 1
    return {"apply": apply, **counts}


async def _main(args):
    factory = create_session_factory(get_settings())
    try:
        result = await repair_publication_dates(factory, apply=args.apply, limit=args.limit)
        print(json.dumps(result, sort_keys=True))
    finally:
        await factory.kw["bind"].dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=100)
    try:
        asyncio.run(_main(parser.parse_args()))
    except Exception:
        raise SystemExit("Publication repair failed; inspect database access and schema") from None
