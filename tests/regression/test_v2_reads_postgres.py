"""Read-side contracts against the existing explicitly disposable PostgreSQL fixture."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.storage.models import Source
from news_agent.v2.models import MarketObservation, ProjectionRun, UniverseMember, UniverseVersion
from news_agent.v2.reads import read_query

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def test_completed_timeline_cutoff_and_current_privacy_revocation(
    sessions, monkeypatch  # noqa: F811
):
    key = uuid4().hex
    now = datetime.now(UTC) - timedelta(minutes=5)
    async with sessions.begin() as session:
        session.add(
            UniverseVersion(
                list_version=key,
                effective_at=now,
                imported_at=now,
                source="synthetic",
                fingerprint=key,
                active=False,
            )
        )
        source = Source(
            name="Synthetic read fixture",
            external_account=key,
            url=f"https://example.invalid/{key}",
            enabled=True,
        )
        session.add(source)
        await session.flush()
        session.add(
            UniverseMember(
                list_version=key,
                issuer_id=key,
                rank=1,
                ticker="SYNTHREAD",
                name="Synthetic",
                industry="Test",
                aliases=["OLDREAD"],
                market_cap=100,
                valuation_date=now.date(),
            )
        )
        observation = MarketObservation(
            source_id=source.id,
            source_identity=key,
            provider_key=key,
            revision=1,
            fingerprint=key,
            title="Synthetic public evidence",
            excerpt="Synthetic facts",
            published_at=now - timedelta(days=2),
            observed_at=now - timedelta(days=2),
            origin="example.invalid",
            public=True,
        )
        session.add(observation)
        await session.flush()

        def payload(event_id, known_at):
            return {
                "themes": [],
                "companies": [],
                "industries": [],
                "events": [
                    {
                        "event_id": event_id,
                        "event_key": key,
                        "revision": event_id,
                        "status": "active",
                        "event_type": "synthetic",
                        "known_at": known_at.isoformat(),
                        "issuer_ids": [key],
                        "materiality": 2,
                        "evidence": [
                            {
                                "id": observation.id,
                                "title": observation.title,
                                "url": None,
                                "excerpt": observation.excerpt,
                            }
                        ],
                    }
                ],
            }

        runs = []
        # The late backfill, future cutoff and incomplete publication must stay outside the pin.
        for index, (cutoff, completed, status) in enumerate(
            [
                (now - timedelta(days=1), now - timedelta(hours=23), "completed"),
                (now, now + timedelta(minutes=1), "completed"),
                (now - timedelta(hours=1), now + timedelta(minutes=2), "completed"),
                (now + timedelta(days=1), now + timedelta(minutes=1), "completed"),
                (now - timedelta(hours=2), now, "building"),
            ],
            start=1,
        ):
            run = ProjectionRun(
                cutoff=cutoff,
                completed_at=completed,
                list_version=key,
                score_version=key,
                status=status,
                payload=payload(index, cutoff),
                coverage={"baseline_available": True, "last_source_success": now.isoformat()},
            )
            session.add(run)
            runs.append(run)
        await session.flush()
        pinned_id, historical_id, observation_id = runs[1].id, runs[0].id, observation.id
    async with sessions.begin() as session:
        response = await read_query(
            session,
            "get_company_timeline",
            {"run_id": pinned_id, "ticker": "OLDREAD"},
            now=now + timedelta(minutes=3),
        )
        assert [item["event_id"] for item in response["items"]] == [1, 2]
        assert [item["run_id"] for item in response["items"]] == [historical_id, pinned_id]
        evidence = await read_query(
            session,
            "get_event_evidence",
            {"run_id": historical_id, "event_id": 1, "revision": 1},
            now=now + timedelta(minutes=3),
        )
        assert evidence["items"][0]["link_status"] == "missing"
        # A recent run outside the requested dates must not consume the scan budget.
        monkeypatch.setattr("news_agent.v2.reads.TIMELINE_RUN_LIMIT", 1)
        historical = await read_query(
            session,
            "get_company_timeline",
            {
                "run_id": pinned_id,
                "ticker": "OLDREAD",
                "start": now - timedelta(days=1),
                "end": now - timedelta(hours=20),
                "newest_first": True,
            },
            now=now + timedelta(minutes=3),
        )
        assert [item["event_id"] for item in historical["items"]] == [1]
    async with sessions.begin() as session:
        observation = await session.get(MarketObservation, observation_id)
        observation.public = False
    async with sessions.begin() as session:
        denied = await read_query(
            session,
            "get_company_timeline",
            {"run_id": pinned_id, "issuer_id": key},
            now=now + timedelta(minutes=3),
        )
        assert denied["status"] == "unavailable"
        assert "run_id" not in denied and "Synthetic facts" not in str(denied)
