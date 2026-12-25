"""A source may be served by two independent processes sharing PostgreSQL."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from urllib.error import HTTPError
from uuid import uuid4

import pytest
from sqlalchemy import delete
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.alerts.collector import FastNewsCollector
from news_agent.graph.nodes import SchedulerNodes, _source_is_due
from news_agent.settings import Settings
from news_agent.storage.models import Source
from news_agent.storage.repositories import SourceRepository

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_fast_and_bulk_share_persistent_cooldown_and_record_one_recovery(
    sessions,  # noqa: F811
):
    now = datetime(2026, 12, 25, tzinfo=UTC)
    url = "https://example.com/" + uuid4().hex
    settings = Settings(_env_file=None, default_source_pack_enabled=False)
    registry = Mock()
    fetch = registry.get.return_value.fetch_items
    fetch.side_effect = [
        HTTPError(url + "?secret", 429, "private", {"Retry-After": "3600"}, None),
        [], [],
    ]
    async with sessions.begin() as session:
        source = Source(name="Test", url=url, external_account=url, config={"alert_enabled": True})
        session.add(source)
        await session.flush()
        key = source.id
    try:
        first = FastNewsCollector(sessions, settings, registry)
        assert (await first._collect_source(key, now))["failed"] == 1
        restarted = FastNewsCollector(sessions, settings, registry)
        assert await restarted._collect_source(key, now + timedelta(minutes=30)) == {}
        async with sessions.begin() as session:
            source = await session.get(Source, key)
            assert not _source_is_due(source, settings, now + timedelta(minutes=59))
            assert source.poll_health["error"] == "http_429"
            assert url not in str(source.poll_health)
            # A delayed bulk commit predating the HTTP failure must not reopen the feed.
            await SourceRepository(session).mark_fetch_result(
                key, fetched_at=now - timedelta(minutes=1), success=True,
            )
        assert await restarted._collect_source(key, now + timedelta(minutes=59)) == {}
        recovered = now + timedelta(hours=1, seconds=2)
        for stamp in (recovered, recovered + timedelta(minutes=2)):
            assert (await restarted._collect_source(key, stamp))["failed"] == 0
        assert fetch.call_count == 3
        async with sessions.begin() as session:
            source = await session.get(Source, key)
            assert [event["error"] for event in source.poll_health["events"]] == ["http_429", None]
            assert not source.config["alert_last_error"]
            assert "alert_lease_token" not in source.config
            # The second fast success created no event. An older 401 must still be stale.
            await SourceRepository(session).mark_fetch_result(
                key, fetched_at=recovered + timedelta(minutes=1),
                success=False, http_status=401, disable_unauthorized=True,
            )
            assert "unauthorized_failures" not in source.config
            assert source.last_error is None and "error" not in source.poll_health
            # The bulk poll was also successful. Keep its own freshness clock.
            bulk_stamp = recovered + timedelta(seconds=30)
            await SourceRepository(session).mark_fetch_result(
                key, fetched_at=bulk_stamp, success=True,
            )
            assert source.last_success_at == bulk_stamp
            assert len(source.poll_health["events"]) == 2
            await SourceRepository(session).mark_fetch_result(
                key, fetched_at=recovered + timedelta(minutes=3),
                success=False, error="private token", http_status=403,
            )
            assert source.last_error == "http_403"
            assert "private" not in str(source.poll_health)
        assert await restarted._collect_source(key, recovered + timedelta(minutes=4)) == {}
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Source).where(Source.id == key))


async def test_capture_rollback_does_not_clear_an_incident(sessions, monkeypatch):  # noqa: F811
    now = datetime.now(UTC)
    url = "https://example.com/" + uuid4().hex
    source = Source(name="Test", url=url, external_account=url, config={"alert_enabled": True})
    async with sessions.begin() as session:
        session.add(source)
        await session.flush()
        key = source.id
    try:
        registry = Mock()
        registry.get.return_value.fetch_items.return_value = []
        settings = Settings(_env_file=None, change_capture_enabled=True)
        monkeypatch.setattr("news_agent.ingestion.pacing.reserve_host", AsyncMock())
        monkeypatch.setattr(
            "news_agent.v2.capture.mark_captured", AsyncMock(side_effect=ValueError("secret"))
        )
        result = await FastNewsCollector(sessions, settings, registry)._collect_source(key, now)
        assert result["failed"] == 1 and result["saved"] == 0
        node = SchedulerNodes.__new__(SchedulerNodes)
        node.session_factory = sessions
        node.settings = settings
        stamp = (now + timedelta(hours=1)).isoformat()
        with pytest.raises(ValueError, match="secret"):
            await node.normalize_dedupe({"metadata": {"capture_successes": [(key, stamp, 10)]}})
        async with sessions() as session:
            source = await session.get(Source, key)
            assert source.poll_health["error"] == "capture_failed"
            assert "secret" not in str(source.poll_health)
            assert source.last_success_at is None
            assert "alert_last_success_at" not in source.config
            assert "alert_lease_token" not in source.config
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(Source).where(Source.id == key))
