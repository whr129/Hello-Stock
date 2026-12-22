import json
from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.domains.news import subagent
from news_agent.domains.news.subagent import (
    NewsSubagent,
    ResourceSection,
    _format_resource_inventory,
)
from news_agent.settings import Settings


def test_format_resource_inventory_includes_counts_and_details() -> None:
    response = _format_resource_inventory(
        [
            ResourceSection(
                name="sources",
                count=2,
                details=("providers: rss: 2", "categories: macro: 1, filings: 1"),
            ),
            ResourceSection(name="articles", count=7, details=("recent: #1 Fed decision",)),
        ]
    )

    assert "Resource inventory:" in response
    assert "- sources: 2" in response
    assert "  providers: rss: 2" in response
    assert "- articles: 7" in response


def test_format_source_pack_lists_checkable_feeds(monkeypatch, tmp_path) -> None:
    source_pack_path = tmp_path / "default-sources.json"
    source_pack_path.write_text(
        json.dumps(
            [
                {
                    "name": "Fed",
                    "provider": "rss",
                    "feed_url": "https://example.com/fed.xml",
                    "category": "macro",
                    "trust_score": 0.98,
                },
                {
                    "name": "FTC",
                    "provider": "rss",
                    "feed_url": "https://example.com/ftc.xml",
                    "category": "policy",
                    "trust_score": 0.95,
                },
            ]
        )
    )
    monkeypatch.setattr(subagent, "SOURCE_PACK_PATH", source_pack_path)

    response = subagent._format_source_pack(["macro"])

    assert "Checkable source pack feeds: 1" in response
    assert "Fed [macro]" in response
    assert "https://example.com/fed.xml" in response
    assert "FTC" not in response


@pytest.mark.parametrize(
    ("args", "pipeline"), [([], "manual_refresh"), (["prices"], "market_prices")]
)
async def test_refresh_starts_requested_pipeline(args, pipeline) -> None:
    agent = NewsSubagent(None, Settings(openai_api_key=""))
    agent.scheduler_control.can_start_refresh = AsyncMock(return_value=True)
    agent.scheduler_control.run_refresh = AsyncMock()
    agent.scheduler_control.format_refresh_summary = Mock(return_value="Refresh completed")

    result = await agent._scheduler_admin({"args": args})

    agent.scheduler_control.run_refresh.assert_awaited_once_with(job_type=pipeline)
    assert result["metadata"]["pipeline"] == pipeline
    assert result["response"] == "Refresh completed"


async def test_refresh_invalid_pipeline_returns_usage_without_running() -> None:
    agent = NewsSubagent(None, Settings(openai_api_key=""))
    agent.scheduler_control.run_refresh = AsyncMock()

    result = await agent._scheduler_admin({"args": ["unknown"]})

    agent.scheduler_control.run_refresh.assert_not_awaited()
    assert "Usage: /refresh" in result["response"]
    assert result["metadata"]["status"] == "invalid_pipeline"
