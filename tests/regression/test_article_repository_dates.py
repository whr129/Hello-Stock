from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.storage.models import Source
from news_agent.storage.repositories import ArticleRepository

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.asyncio
async def test_repoll_recovers_and_corrects_timestamp_without_changing_content(sessions):  # noqa: F811
    async with sessions.begin() as session:
        source = Source(name="dates", url="https://example.org/" + uuid4().hex,
                        external_account="", provider="rss")
        session.add(source)
        await session.flush()
        repo = ArticleRepository(session)
        args = dict(source_id=source.id, url="https://example.org/" + uuid4().hex,
                    title="Stable title", content_hash="stable", category="markets",
                    extracted_text="Unchanged body", published_at=None)
        first, created = await repo.upsert_article(**args)
        assert created and first.published_at is None
        original_revision = first.revision
        stamp = datetime.now(UTC) - timedelta(days=1)
        updated, changed = await repo.upsert_article(**{**args, "published_at": stamp})
        assert changed and updated.published_at == stamp
        assert updated.provider_metadata["publication_time_recovered"] is True
        assert updated.revision == original_revision + 1
        corrected = stamp + timedelta(hours=1)
        updated, changed = await repo.upsert_article(**{**args, "published_at": corrected})
        assert changed and updated.published_at == corrected
        revision = updated.revision
        updated, changed = await repo.upsert_article(**{**args, "published_at": corrected})
        assert not changed and updated.revision == revision
        updated, changed = await repo.upsert_article(**args)
        assert not changed and updated.published_at == corrected

        updated, changed = await repo.upsert_article(**{**args, "title": "Corrected body"})
        assert changed and "publication_time_recovered" not in updated.provider_metadata
