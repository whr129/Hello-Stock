from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from news_agent.bot.research_replies import resolve_reply
from news_agent.discovery.reports import ReportRequest

NOW = datetime(2026, 12, 29, 12, tzinfo=UTC)


def factory(items, **overrides):
    meta = {
        "version": 1,
        "start": (NOW - timedelta(days=1)).isoformat(),
        "end": NOW.isoformat(),
        "as_of": NOW.isoformat(),
        "items": items,
        **overrides,
    }
    session = AsyncMock()
    session.scalar.return_value = SimpleNamespace(run_metadata=meta)
    result = MagicMock()
    result.return_value.__aenter__ = AsyncMock(return_value=session)
    return result


async def test_exact_reply_preserves_original_cutoff_and_current_reader_rechecks():
    req = await resolve_reply(
        factory([{"id": "event", "refs": ["event@1.action"]}]),
        7,
        9,
        "Show me the evidence",
        NOW + timedelta(days=2),
    )
    assert isinstance(req, ReportRequest)
    assert req.references == ("event@1.action",)
    assert req.as_of == req.end == NOW and req.baseline is None


async def test_selection_cannot_guess_or_escape_saved_items():
    db = factory([{"refs": ["old@1.action"]}, {"refs": ["second@2.action"]}])
    assert "2 items" in await resolve_reply(db, 7, 9, "why?", NOW)
    result = await resolve_reply(db, 7, 9, "evidence 2", NOW)
    assert result.references == ("second@2.action",)
    assert "Choose an item" in await resolve_reply(db, 7, 9, "0", NOW)
    assert "Choose an item" in await resolve_reply(db, 7, 9, "99", NOW)


@pytest.mark.parametrize(
    "items,overrides",
    [
        ([{"refs": ["x"]}], {"version": 2}),
        ([{"refs": ["x"]}], {"as_of": (NOW + timedelta(days=1)).isoformat()}),
        ([{"refs": [""]}], {}),
        ([{"refs": "x"}], {}),
        ([{"refs": ["x"]}], {"start": "broken"}),
    ],
)
async def test_invalid_or_future_references_are_unavailable(items, overrides):
    assert "unavailable" in await resolve_reply(factory(items, **overrides), 7, 9, "why", NOW)


async def test_empty_receipt_and_unrecognized_message_never_guess_evidence():
    assert "no saved evidence" in await resolve_reply(factory([]), 7, 9, "why", NOW)
    db = factory([])
    db.return_value.__aenter__.return_value.scalar.return_value = None
    assert await resolve_reply(db, 7, 9, "why", NOW) is None
    assert await resolve_reply(db, -1, 9, "why", NOW) is None
