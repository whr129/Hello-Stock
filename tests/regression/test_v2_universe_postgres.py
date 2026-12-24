"""Run against the same explicit disposable database as the existing migration suite."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.v2.models import UniverseMember, UniverseVersion
from news_agent.v2.universe import UniverseInput, import_universe, members_as_of

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [500, 6])
async def test_atomic_roster_import_and_idempotent_activation(sessions, size):  # noqa: F811
    payload = {
        "list_version": "placeholder",
        "effective_at": "2026-12-01T00:00:00Z",
        "source": "Synthetic integration test",
        "currency": "USD",
        "members": [
            {
                "issuer_id": f"issuer-{i:04}",
                "ticker": f"TEST{i}",
                "name": f"Company {i}",
                "industry": "Retail",
                "market_cap": "100.00",
                "valuation_date": datetime.now(UTC).date(),
                "exchange": "NASDAQ",
                "security_type": "operating_company",
            }
            for i in range(size)
        ],
    }
    if size < 500:
        payload["focus_size"] = size
    payload["list_version"] = "synthetic-" + uuid4().hex
    payload["effective_at"] = datetime.now(UTC).isoformat()
    roster = UniverseInput.model_validate(payload)
    now = datetime.now(UTC)
    async with sessions.begin() as session:
        before = await session.scalar(select(func.count()).select_from(UniverseMember))
        result = await import_universe(session, roster, activate=True, now=now)
        assert result["created"] and result["active"]
        result = await import_universe(session, roster, activate=True, now=now)
        assert not result["created"]
        assert (
            await session.scalar(select(func.count()).select_from(UniverseMember)) == before + size
        )
        assert (
            await session.scalar(
                select(func.count()).select_from(UniverseVersion).where(UniverseVersion.active)
            )
            == 1
        )
    async with sessions.begin() as session:
        assert len(await members_as_of(session, now)) == size
        assert all(
            row.list_version == roster.list_version for row in await members_as_of(session, now)
        )
    payload["members"][0]["name"] = "Conflicting replacement"
    with pytest.raises(ValueError, match="different data"):
        async with sessions.begin() as session:
            await import_universe(session, UniverseInput.model_validate(payload))
    async with sessions.begin() as session:
        saved = await session.get(UniverseMember, (roster.list_version, "issuer-0000"))
        assert saved.name == "Company 0"
