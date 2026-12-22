from unittest.mock import AsyncMock

import pytest

from news_agent.graph.nodes import _source_has_required_credentials
from news_agent.settings import Settings
from news_agent.storage.repositories import SourceRepository


async def test_source_defaults_preserve_config_and_trust_score() -> None:
    repository = SourceRepository(AsyncMock())
    repository.add_source = AsyncMock()
    source = {
        "provider": "finnhub",
        "external_account": "NVDA",
        "config": {"api_key": "test"},
        "trust_score": "0.75",
    }

    assert _source_has_required_credentials(source, Settings(finnhub_api_key=""))
    await repository.ensure_default_sources([source])

    assert repository.add_source.await_args is not None
    assert repository.add_source.await_args.kwargs["config"] == {"api_key": "test"}
    assert repository.add_source.await_args.kwargs["trust_score"] == 0.75


@pytest.mark.parametrize("field", ["config", "trust_score"])
async def test_source_defaults_reject_invalid_types_before_insertion(field) -> None:
    repository = SourceRepository(AsyncMock())
    repository.add_source = AsyncMock()
    source = {"provider": "rss", "feed_url": "https://example.com/rss", field: object()}

    with pytest.raises(TypeError):
        await repository.ensure_default_sources([source])

    repository.add_source.assert_not_awaited()
    if field == "config":
        with pytest.raises(TypeError):
            _source_has_required_credentials(source, Settings())
