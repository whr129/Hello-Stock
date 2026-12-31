"""Run both evidence paths against one disposable, rollback-only PostgreSQL transaction."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker
from test_alert_storage_postgres import URL
from test_rss_revision_order_postgres import rss_session  # noqa: F401

from news_agent.ingestion.publisher import Download
from news_agent.settings import Settings
from news_agent.v2 import article_reading as reader
from news_agent.v2 import headlines, issuer_feeds
from news_agent.v2.feed_catalog import ISSUER_FEEDS
from news_agent.v2.models import ArticleReading, MarketObservation

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_publisher_and_release_merge_without_promoting_publisher(
    rss_session, monkeypatch,  # noqa: F811
):
    factory = async_sessionmaker(
        rss_session.bind, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    now = datetime.now(UTC) - timedelta(minutes=10)
    media = f"https://example.org/news/{uuid4().hex}"
    url = "https://investor.equinix.com/news-events/press-releases/detail/35/" + uuid4().hex
    member = dict(ticker="EQIX", issuer_id=ISSUER_FEEDS["EQIX"][2], name="Equinix")
    async with factory.begin() as session:
        scope = await headlines.configure_scope(session, {"members": [member]})
        source = await issuer_feeds.issuer_source(session, "EQIX")

    async def release(amount, revision):
        async with factory.begin() as session:
            await issuer_feeds._capture_release(session, source, "EQIX", dict(
                url=url, title="Equinix quarterly results", published_at=now - timedelta(hours=1),
                text=f"Equinix reported revenue of USD {amount} billion for Q3 2026.",
            ), now + timedelta(minutes=revision))

    await release("2", 1)
    title = "Equinix reports quarterly earnings and revenue of $2 billion"
    monkeypatch.setattr(
        headlines, "fetch_headlines", lambda: (now, [dict(title=title, link=media)])
    )
    assert (await headlines.collect_headlines(factory, now=now))["saved"] == 1
    page = Download(("Equinix posted revenue of USD 2000 million in Q3 2026.",), now)
    monkeypatch.setattr(reader, "download", AsyncMock(return_value=page))
    monkeypatch.setattr(reader, "send_request", AsyncMock(side_effect=AssertionError))
    grant = dict(
        source="fixture", publisher="Press", host="example.org", path="/news/",
        rights_ref="fictional", uses=["fetch", "store", "index", "quote"], quote_limit=200,
        valid_from=(now - timedelta(days=1)).isoformat(),
        expires=(now + timedelta(days=1)).isoformat(),
    )
    launch = dict(
        approved=True, scope_id=scope["scope_id"], database="news_agent_alert_tests",
        publishers=[grant],
    )
    settings = Settings(_env_file=None, change_capture_enabled=True,
                        article_reading_launch_json=json.dumps(launch))

    async def current():
        async with factory() as session:
            return await reader.recent_events(session, settings, grouped=True)

    result = await reader.read_cycle(factory, settings)
    assert result["events"] == 2 and result["issuer_events"] == 1
    group, = await current()
    assert group["status"] == "issuer_release" and group["tickers"] == ["EQIX"]
    assert group["issuing_tickers"] == ["EQIX"]
    assert {s["status"] for s in group["evidence"]} == {"reported_unverified", "issuer_release"}
    assert {s["issuer_ticker"] for s in group["evidence"]} == {None, "EQIX"}
    assert len(group["evidence"]) == 2
    assert (await reader.read_cycle(factory, settings))["events"] == 0

    await release("3", 2)
    media_only, = await current()
    assert media_only["status"] == "reported_unverified"
    assert media_only["issuing_tickers"] == []
    await reader.read_cycle(factory, settings)
    conflict = await current()
    assert len(conflict) == 2 and all(g["status"] == "conflict" for g in conflict)
    assert sorted(e["revision"] for g in conflict for e in g["evidence"]) == [1, 2]

    settings.article_reading_launch_json = json.dumps(dict(launch, publishers=[]))
    official, = await current()
    assert official["status"] == "issuer_release" and len(official["evidence"]) == 1
    assert official["evidence"][0]["quotes"] == {}
    assert official["evidence"][0]["event"]["amount"] == "3000000000"
    async with factory.begin() as session:
        current_source = await issuer_feeds.issuer_source(session, "EQIX")
        current_source.enabled = False
        observations = select(MarketObservation.id).where(MarketObservation.url == url)
        readings = list(await session.scalars(select(ArticleReading).where(
            ArticleReading.observation_id.in_(observations)
        )))
        assert len(readings) == 2 and all("paragraphs" not in r.receipt for r in readings)
    assert not await current()
    reader.download.assert_awaited_once()
    reader.send_request.assert_not_called()
