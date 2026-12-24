"""Preview or explicitly opt in the three supported non-SEC research feeds."""

import argparse
import asyncio
import json

from sqlalchemy import select, text

from news_agent.storage.database import create_session_factory
from news_agent.storage.models import Source
from news_agent.v2.eligibility import FEEDS, PILOT_FEEDS, approved_source


async def configure_sources(session, *, apply: bool = False) -> list[dict]:
    if apply:
        await session.execute(text("SELECT pg_advisory_xact_lock(72819432)"))
    else:
        await session.execute(text("SET TRANSACTION READ ONLY"))
    rows = list(await session.scalars(select(Source).order_by(Source.id)))
    result = []
    for kind in PILOT_FEEDS:
        host, path = FEEDS[kind]
        url = "https://" + host + path
        candidates = []
        for row in rows:
            probe = Source(
                url=row.url,
                external_account=row.external_account,
                provider=row.provider,
                owner_user_id=row.owner_user_id,
                enabled=True,
                config={
                    **(row.config or {}),
                    "research_enabled": True,
                    "research_review_kind": kind,
                },
            )
            if approved_source(probe) == kind:
                candidates.append(row)
        if len(candidates) > 1:
            raise ValueError(f"Multiple compatible {kind} sources require explicit consolidation")
        row = candidates[0] if candidates else next((r for r in rows if r.url == url), None)
        if row and (row.owner_user_id is not None or row.provider != "rss"):
            raise ValueError(f"Existing {kind} URL belongs to an incompatible source")
        config = dict(row.config or {}) if row else {}
        config.update(research_enabled=True, research_review_kind=kind, discovery_enabled=True)
        probe = Source(
            url=row.url if row else url,
            external_account=row.external_account if row else url,
            provider="rss",
            owner_user_id=None,
            enabled=True,
            config=config,
        )
        if approved_source(probe) != kind:
            raise ValueError(f"Existing {kind} feed configuration requires explicit correction")
        result.append(
            {
                "kind": kind,
                "action": "update" if row else "create",
                "source_id": row.id if row else None,
            }
        )
        if apply:
            if row is None:
                row = Source(
                    name=kind,
                    url=url,
                    external_account=url,
                    provider="rss",
                    category="markets",
                    fetch_mode="poll",
                    trust_score=1.0,
                )
                session.add(row)
            row.enabled = True
            row.config = config
    return result


async def _main(args) -> None:
    factory = create_session_factory()
    try:
        async with factory.begin() as session:
            result = await configure_sources(session, apply=args.apply)
        print(json.dumps(result, indent=2))
    finally:
        await factory.kw["bind"].dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    asyncio.run(_main(parser.parse_args()))


if __name__ == "__main__":
    main()
