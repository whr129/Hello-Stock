"""Publisher attribution and selection do not require network or model calls."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from news_agent.bot.public_evidence import _publisher, public_evidence


@pytest.mark.parametrize(
    ("url", "author", "metadata", "excerpt", "expected"),
    [
        (
            "https://www.nasdaq.com/a",
            "Jane Doe, The Motley Fool",
            {},
            "",
            ("fool.com", "The Motley Fool via nasdaq.com"),
        ),
        (
            "https://www.nasdaq.com/a",
            None,
            {"publisher": {"name": "The Motley Fool"}},
            "",
            ("fool.com", "The Motley Fool via nasdaq.com"),
        ),
        (
            "https://www.nasdaq.com/a",
            None,
            {},
            "The Motley Fool has a disclosure policy.",
            ("fool.com", "The Motley Fool via nasdaq.com"),
        ),
        (
            "https://www.nasdaq.com/a",
            None,
            {},
            "Nvidia works with The Motley Fool.",
            ("nasdaq.com", "nasdaq.com (original publisher unavailable)"),
        ),
        ("https://www.fool.com/a", None, {}, "", ("fool.com", "The Motley Fool")),
    ],
)
def test_publisher_requires_explicit_attribution(url, author, metadata, excerpt, expected):
    assert _publisher(url, author, metadata, excerpt) == expected


def lookup_factory(now, *, saved_root=False):
    rows = []
    for index, (host, author) in enumerate(
        [
            ("nasdaq.com", "Jane Doe, The Motley Fool"),
            ("fool.com", None),
            ("nasdaq.com", "John Doe, The Motley Fool"),
            ("reuters.com", None),
        ],
        start=1,
    ):
        rows.append(
            (
                SimpleNamespace(
                    id=index,
                    revision=1,
                    title=(
                        "Nvidia Announces New Chip Factory After Winning A Large Contract | "
                        + ("CNBC", "Magic 93.7", "Reuters", "Nasdaq")[index - 1]
                        if saved_root
                        else f"Nvidia shipment update {index}"
                    ),
                    excerpt=None if saved_root else f"New shipment details {index}.",
                    url=f"https://{host}/article-{index}",
                    metadata_json={"story_root_id": 99, "story_match": "hybrid"}
                    if saved_root
                    else {},
                    published_at=now - timedelta(hours=1),
                ),
                author,
                {},
                SimpleNamespace(url=f"https://{host}/feed"),
            )
        )
    session = AsyncMock()
    session.scalar.return_value = None

    async def execute(statement):
        # Compile real SQL as well as checking selection behavior without a database.
        statement.compile(dialect=postgresql.dialect())
        return rows

    session.execute.side_effect = execute
    factory = MagicMock()
    factory.begin.return_value.__aenter__.return_value = session
    return factory


async def test_syndicated_results_keep_one_receipt_when_saved_root_is_outside_window():
    now = datetime(2026, 12, 29, tzinfo=UTC)
    result = await public_evidence(lookup_factory(now, saved_root=True), "NVDA", now)
    assert [item["refs"] for item in result] == [["news:1"]]


async def test_public_evidence_prefers_publishers_then_fills_three_relevant_rows():
    now = datetime(2026, 12, 29, 12, tzinfo=UTC)
    result = await public_evidence(lookup_factory(now), "NVDA", now)
    assert [item["id"] for item in result] == ["1", "4", "2"]
    assert result[0]["source"].startswith("The Motley Fool via nasdaq.com")
    assert result[1]["source"].startswith("reuters.com")
    assert result[2]["source"].startswith("The Motley Fool ·")
    assert result[0]["refs"] == ["news:1"]


async def test_weekly_window_accepts_seven_local_days_but_rejects_unbounded_lookup():
    now = datetime(2026, 12, 29, 12, tzinfo=UTC)
    result = await public_evidence(
        lookup_factory(now), "", now, since=now - timedelta(days=7, hours=1)
    )
    assert len(result) == 1  # Topic diversity remains in effect for broad date lookups.
    for since in (now - timedelta(days=8), now + timedelta(seconds=1), now.replace(tzinfo=None)):
        with pytest.raises(ValueError, match="Invalid public press window"):
            await public_evidence(lookup_factory(now), "", now, since=since)


async def test_daily_press_uses_only_current_registry_aliases(monkeypatch):
    now = datetime(2026, 12, 29, 12, tzinfo=UTC)
    factory = lookup_factory(now)
    session = factory.begin.return_value.__aenter__.return_value
    monkeypatch.setattr(
        "news_agent.bot.public_evidence.sector_keywords_from_settings", lambda _: {}
    )
    monkeypatch.setattr(
        "news_agent.bot.public_evidence._alias_map_from_settings", lambda _: {"nvidia": "NVDA"}
    )
    companies = [{"issuer_id": "sample", "name": "Synthetic", "ticker": "SYN"}]
    session.scalar.return_value = companies
    assert await public_evidence(factory, "", now, since=now - timedelta(days=1)) == []
    companies[0]["news_names"] = ["Nvidia"]
    rows = await public_evidence(factory, "", now, since=now - timedelta(days=1))
    assert len(rows) == 1 and rows[0]["title"].startswith("Nvidia")
