from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.alerts.storage import (
    AlertRepository,
    MarketAlertDelivery,
    MarketAlertEvent,
)

NOW = datetime(2026, 10, 30, 18, tzinfo=UTC)
TOKEN = "owned-lease"
def result(item=None, *, items=(), rowcount=0):
    return Mock(
        scalar_one=Mock(return_value=item),
        scalar_one_or_none=Mock(return_value=item),
        scalars=Mock(return_value=list(items)),
        rowcount=rowcount,
    )


def session_for(*results):
    return SimpleNamespace(
        execute=AsyncMock(side_effect=list(results)),
        flush=AsyncMock(),
        commit=AsyncMock(),
        get=AsyncMock(),
    )


def delivery(**overrides):
    values = {
        "id": 9,
        "event_id": 2,
        "decision_id": 7,
        "revision": 1,
        "status": "sending",
        "attempts": 1,
        "lease_token": TOKEN,
        "lease_expires_at": NOW + timedelta(minutes=2),
        "chunks": ["first", "second"],
        "chunks_sent": 0,
        "message_ids": [],
    }
    return MarketAlertDelivery(**(values | overrides))


async def test_chunk_checkpoints_preserve_order_and_stop_conflicting_replays() -> None:
    item = delivery()
    session = session_for(*(result(item) for _ in range(7)))
    repository = AlertRepository(session)
    await repository.checkpoint_chunk(9, TOKEN, 0, 101, now=NOW)
    await repository.checkpoint_chunk(9, TOKEN, 0, 101, now=NOW)
    assert item.chunks_sent == 1
    assert item.message_ids == [101]
    with pytest.raises(ValueError, match="conflicts"):
        await repository.checkpoint_chunk(9, TOKEN, 0, 999, now=NOW)
    with pytest.raises(ValueError, match="in order"):
        await repository.checkpoint_chunk(9, TOKEN, 2, 103, now=NOW)
    with pytest.raises(ValueError, match="every chunk"):
        await repository.finish_delivery(9, TOKEN, status="delivered", now=NOW)
    await repository.checkpoint_chunk(9, TOKEN, 1, 102, now=NOW)
    await repository.finish_delivery(9, TOKEN, status="delivered", now=NOW)
    assert item.message_ids == [101, 102]
    assert item.status == "delivered"
    assert item.delivered_at == NOW


async def test_known_old_event_revision_does_not_roll_back_latest_material_facts() -> None:
    event = MarketAlertEvent(
        id=2,
        event_key="issuer:event",
        revision=2,
        revision_key="corrected",
        revision_history=["original", "corrected"],
        payload={"fact": "corrected"},
        tickers=["ABC"],
        aliases=[],
        evidence=[{"url": "https://example.test/correction"}],
    )
    session = session_for(result(), result(event))

    saved = await AlertRepository(session).register_event(
        "issuer:event",
        scope="ABC",
        event_type="guidance",
        tickers=["ABC"],
        evidence=[{"url": "https://example.test/original"}],
        payload={"fact": "old"},
        revision_key="original",
        now=NOW,
        aliases=["other-provider-id"],
    )

    assert saved.revision == 2
    assert saved.revision_key == "corrected"
    assert saved.payload == {"fact": "corrected"}
    assert saved.aliases == ["other-provider-id"]
    assert len(saved.evidence) == 2
