"""Reserve host request slots across collectors sharing PostgreSQL."""

import asyncio
import hashlib
import math
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, select


def provider_host(source) -> str:
    configured = (source.config or {}).get("feed_url") or source.external_account or source.url
    known = {
        "alpha_vantage": "www.alphavantage.co",
        "finnhub": "finnhub.io",
        "polygon": "api.polygon.io",
    }
    host = known.get(source.provider) or (urlsplit(configured).hostname or "")
    return "sec.gov" if host == "sec.gov" or host.endswith(".sec.gov") else host


def host_interval(source) -> float:
    try:
        interval = float((source.config or {}).get("provider_min_interval_seconds", 1))
    except (ValueError, TypeError):
        interval = 1
    if not math.isfinite(interval):
        interval = 1
    return max(interval, 0.2 if provider_host(source) == "sec.gov" else 0.1)


async def reserve_host(factory, source) -> None:
    from news_agent.v2.models import SourceCursor

    host = provider_host(source)
    if not host:
        raise ValueError("source has no provider host")
    key = "rate:" + host
    lock = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big", signed=True)
    async with factory() as session:
        await session.execute(select(func.pg_advisory_xact_lock(lock)))
        now = datetime.now(UTC)
        cursor = await session.get(SourceCursor, key)
        next_at = (cursor.cursor or {}).get("next_at") if cursor else None
        slot = max(now, datetime.fromisoformat(next_at)) if next_at else now
        if cursor is None:
            cursor = SourceCursor(source_identity=key)
            session.add(cursor)
        cursor.cursor = {"next_at": (slot + timedelta(seconds=host_interval(source))).isoformat()}
        cursor.updated_at = now
        await session.commit()
    await asyncio.sleep(max(0, (slot - datetime.now(UTC)).total_seconds()))
