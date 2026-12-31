from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

from news_agent.storage.repositories import SourceRepository


async def test_only_repeated_typed_unauthorized_responses_disable_source():
    source = SimpleNamespace(config={}, enabled=True, last_error=None, last_fetched_at=None)
    repository = SourceRepository(AsyncMock())
    repository.get_by_id = AsyncMock(return_value=source)
    for status in (401, 403, 401):
        await repository.mark_fetch_result(
            1, fetched_at=datetime.now(UTC), success=False, error="unavailable",
            http_status=status, disable_unauthorized=True,
        )
        assert source.enabled
    await repository.mark_fetch_result(
        1, fetched_at=datetime.now(UTC), success=False, error="unauthorized",
        http_status=401, disable_unauthorized=True,
    )
    assert not source.enabled
    assert source.config["quarantined_http_status"] == 401
