from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.v2.eligibility import approved_source
from news_agent.v2.sources import configure_sources


def source(**kwargs):
    return SimpleNamespace(
        id=1, url="https://www.federalreserve.gov/feeds/press_monetary.xml",
        external_account="", provider="rss", owner_user_id=None, enabled=True, **kwargs,
    )


@pytest.mark.asyncio
async def test_source_preview_writes_nothing_and_apply_preserves_other_config():
    row = source(config={"alert_enabled": False, "research_enabled": False})
    session = SimpleNamespace(
        execute=AsyncMock(), scalars=AsyncMock(return_value=[row]), add=Mock()
    )
    preview = await configure_sources(session)
    assert {item["kind"] for item in preview} == {"fed_policy", "bls_jobs", "bls_cpi"}
    assert not session.add.called and not row.config["research_enabled"]
    await configure_sources(session, apply=True)
    assert row.config["alert_enabled"] is False
    assert row.config["research_enabled"] is True
    assert approved_source(row) == "fed_policy"
    assert session.add.call_count == 2


@pytest.mark.asyncio
async def test_source_configuration_rejects_private_or_redirected_existing_feed():
    for patch in ({"owner_user_id": 42}, {"config": {"feed_url": "https://other.example/rss"}}):
        row = source(config={})
        for key, value in patch.items():
            setattr(row, key, value)
        session = SimpleNamespace(
            execute=AsyncMock(), scalars=AsyncMock(return_value=[row]), add=Mock()
        )
        with pytest.raises(ValueError, match="incompatible|correction"):
            await configure_sources(session, apply=True)
        session.add.assert_not_called()
