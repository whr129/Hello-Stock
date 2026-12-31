"""Publisher attribution and selection do not require network or model calls."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql

from news_agent.bot.public_evidence import public_evidence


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
