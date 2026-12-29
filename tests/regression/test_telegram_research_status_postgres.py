"""Current access checks for requested private leads, in isolated PostgreSQL only."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.bot.research_status import _discovery_state
from news_agent.storage.models import Source
from news_agent.v2.capture import capture_item
from news_agent.v2.models import MarketObservation, Theme

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_leads_recheck_current_sources_and_withdrawals(sessions):  # noqa: F811
    now = datetime.now(UTC)
    tag = uuid4().hex
    source_ids, observation_ids = [], []
    theme_id = f"test-status-{tag}"
    try:
        async with sessions.begin() as session:
            for index in range(3):
                url = f"https://host{index}.invalid/{tag}"
                source = Source(
                    name=tag,
                    url=url,
                    external_account=url,
                    enabled=True,
                    config={"discovery_enabled": True},
                )
                session.add(source)
                await session.flush()
                source_ids.append(source.id)
                row = await capture_item(
                    session,
                    source,
                    url=url,
                    title=f"Issuer {index} ships optical modules",
                    text=f"Issuer {index} shipped different hardware to a distinct customer.",
                    published_at=now - timedelta(hours=1),
                    observed_at=now,
                    eligible=False,
                    metadata={},
                )
                observation_ids.append(row.id)
            session.add(
                Theme(
                    id=theme_id,
                    version=1,
                    name=tag,
                    status="candidate",
                    known_at=now,
                    definition="Review required. Evidence observation IDs: "
                    + ", ".join(map(str, observation_ids)),
                )
            )
        assert tag in (await _discovery_state(sessions, now))["leads"]
        async with sessions.begin() as session:
            source = await session.get(Source, source_ids[0])
            source.enabled = False
        assert tag not in (await _discovery_state(sessions, now))["leads"]
        async with sessions.begin() as session:
            source = await session.get(Source, source_ids[0])
            source.enabled = True
            row = await session.get(MarketObservation, observation_ids[0])
            row.metadata_json = {**row.metadata_json, "withdrawn": True}
        assert tag not in (await _discovery_state(sessions, now))["leads"]
        async with sessions.begin() as session:
            row = await session.get(MarketObservation, observation_ids[0])
            row.metadata_json = {**row.metadata_json, "withdrawn": False}
            session.add(
                Theme(
                    id=theme_id,
                    version=2,
                    name=tag,
                    status="suspended",
                    known_at=now,
                    definition="Owner reversal",
                )
            )
        assert tag not in (await _discovery_state(sessions, now))["leads"]
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Theme).where(Theme.id == theme_id))
            await session.execute(
                delete(MarketObservation).where(MarketObservation.id.in_(observation_ids))
            )
            await session.execute(delete(Source).where(Source.id.in_(source_ids)))


async def test_public_press_publisher_metadata_matches_observation_revision(sessions):  # noqa: F811
    from news_agent.bot.public_evidence import public_evidence
    from news_agent.storage.models import Article

    now, tag = datetime.now(UTC), uuid4().hex
    source_ids, article_ids, observation_ids = [], [], []
    try:
        async with sessions.begin() as session:
            for index, host in enumerate(("nasdaq.com", "fool.com", "nasdaq.com", "reuters.com")):
                url = f"https://{host}/{tag}/{index}"
                source = Source(
                    name=tag,
                    url=url,
                    external_account=url,
                    enabled=True,
                    config={"discovery_enabled": True},
                )
                session.add(source)
                await session.flush()
                source_ids.append(source.id)
                article = Article(
                    source_id=source.id,
                    url=url,
                    title=f"{tag} Nvidia shipment {index}",
                    author="Jane Doe, The Motley Fool" if host == "nasdaq.com" else None,
                    content_hash=f"{tag}{index}",
                    revision=1,
                )
                session.add(article)
                await session.flush()
                article_ids.append(article.id)
                observation = await capture_item(
                    session,
                    source,
                    url=url,
                    title=article.title,
                    text=f"Shipment {index} expanded capacity.",
                    published_at=now - timedelta(minutes=index + 1),
                    observed_at=now,
                    eligible=False,
                    metadata={},
                    article=article,
                )
                observation_ids.append(observation.id)
        result = await public_evidence(sessions, tag, now)
        assert [item["id"] for item in result] == [
            str(observation_ids[index]) for index in (0, 3, 1)
        ]
        assert result[0]["source"].startswith("The Motley Fool via nasdaq.com")
        exact = await public_evidence(sessions, "", now, observation_id=observation_ids[0])
        assert exact == [result[0]]
        async with sessions.begin() as session:
            article = await session.get(Article, article_ids[0])
            article.revision = 2
        exact = await public_evidence(sessions, "", now, observation_id=observation_ids[0])
        assert "original publisher unavailable" in exact[0]["source"]
    finally:
        async with sessions.begin() as session:
            await session.execute(
                delete(MarketObservation).where(MarketObservation.id.in_(observation_ids))
            )
            await session.execute(delete(Article).where(Article.id.in_(article_ids)))
            await session.execute(delete(Source).where(Source.id.in_(source_ids)))
