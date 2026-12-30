"""Run against the same explicit disposable database as the existing migration suite."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.v2.models import UniverseMember, UniverseVersion
from news_agent.v2.universe import UniverseInput, import_universe, members_as_of

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.asyncio
async def test_atomic_roster_import_and_idempotent_activation(sessions):  # noqa: F811
    size = 500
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


async def test_old_roster_is_retained_but_cannot_supply_new_issuer_links(sessions):  # noqa: F811
    now = datetime.now(UTC)
    key = uuid4().hex
    async with sessions() as session:
        session.add(
            UniverseVersion(
                list_version=key,
                effective_at=now,
                imported_at=now,
                activated_at=now,
                retired_at=now + timedelta(seconds=1),
                source="archived",
                fingerprint=key,
            )
        )
        await session.flush()
        session.add(
            UniverseMember(
                list_version=key,
                rank=1,
                issuer_id=key,
                ticker="OLD",
                name="Historical",
                industry="Test",
                market_cap=100,
                valuation_date=now.date(),
            )
        )
        await session.flush()
        assert [m.issuer_id for m in await members_as_of(session, now)] == [key]
        assert await members_as_of(session, now + timedelta(seconds=1)) == []
        assert (await session.get(UniverseMember, (key, key))).ticker == "OLD"
