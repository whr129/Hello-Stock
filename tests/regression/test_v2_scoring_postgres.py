"""Transactional cost and immutable-publication checks in the disposable test database."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select, text, update
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.alerts.decision import JevDecision, JevUsage
from news_agent.alerts.openai_decision import OPENAI_DECISION_MODEL
from news_agent.storage.models import Source
from news_agent.v2.capture import capture_item, event_key
from news_agent.v2.models import (
    EventAssessment,
    EventEvidence,
    EventIssuer,
    EventRevision,
    MarketObservation,
    ProjectionRun,
    ResearchBudget,
    UniverseMember,
    UniverseVersion,
)
from news_agent.v2.projection import publish_projection
from news_agent.v2.scoring import ResearchScoringService, reconcile_assessment
from news_agent.v2.telegram import event_text

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


async def seed(factory):
    now = datetime.now(UTC)
    key = uuid4().hex
    async with factory.begin() as session:
        await session.execute(update(UniverseVersion).values(active=False))
        await session.execute(text("DELETE FROM research_budgets"))
        session.add(
            UniverseVersion(
                list_version=key,
                effective_at=now - timedelta(days=1),
                imported_at=now,
                activated_at=now,
                source="synthetic",
                fingerprint=key,
                active=True,
            )
        )
        await session.flush()
        session.add(
            UniverseMember(
                list_version=key,
                issuer_id=key,
                rank=1,
                ticker="SYNTH",
                name="Synthetic",
                industry="Test",
                market_cap=100,
                valuation_date=now.date(),
            )
        )
        source = await session.scalar(
            select(Source).where(
                Source.url == "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K",
            )
        )
        if source is None:
            source = Source(
                name="Synthetic official feed",
                external_account="",
                url="https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K",
            )
            session.add(source)
        source.enabled, source.owner_user_id, source.external_account = True, None, ""
        source.config = {"research_enabled": True, "research_review_kind": "sec_8k"}
        source.last_success_at = now
        await session.flush()
        ids = []
        for index in range(2):
            observation = MarketObservation(
                source_id=source.id,
                source_identity=key,
                provider_key=str(index),
                revision=1,
                fingerprint=key,
                title="Synthetic earnings",
                excerpt="Synthetic revenue rose.",
                url=f"https://www.sec.gov/Archives/edgar/data/1/{key}/{index}.htm",
                published_at=now,
                observed_at=now,
                origin="sec.gov",
                public=True,
                eligible=True,
                metadata_json={
                    "filing_form": "8-K",
                    "filing_items": ["2.02"],
                    "accession_number": f"0000000001-26-00000{index}",
                },
            )
            event = EventRevision(
                event_key=key + str(index),
                revision=1,
                event_type="earnings",
                known_at=now,
                status="active",
            )
            session.add_all([observation, event])
            await session.flush()
            session.add(
                EventEvidence(
                    event_revision_id=event.id,
                    observation_id=observation.id,
                    relationship="supports",
                )
            )
            await session.flush()
            session.add(
                EventIssuer(
                    event_revision_id=event.id,
                    observation_id=observation.id,
                    issuer_id=key,
                    relationship="direct",
                )
            )
            ids.append(event.id)
    return ids, now, key


class FakeClient:
    def __init__(self, *, unknown=False):
        self.calls, self.unknown = 0, unknown

    async def assess(self, payload, *, tickers):
        self.calls += 1
        await asyncio.sleep(0)
        if self.unknown:
            raise TimeoutError("synthetic unresolved provider call")
        return JevDecision(
            delivery="ignore",
            confidence=0.8,
            materiality=2.5,
            event_type="earnings",
            reason_code="routine_update",
            sentiments={},
            provider="openai",
            model=OPENAI_DECISION_MODEL,
            attempts=1,
            request_id="synthetic-request",
            usage=JevUsage(input_tokens=10, output_tokens=0, cost=0.01),
            probabilities={"materiality": {"0": 0.0, "1": 0.0, "2": 0.5, "3": 0.5}},
        )


def service(factory, client):
    return ResearchScoringService(
        factory,
        SimpleNamespace(
            research_decisions_enabled=True,
            research_monthly_budget_usd=0.05,
            research_request_reserve_usd=0.05,
        ),
        client=client,
    )


@pytest.mark.asyncio
async def test_reprints_keep_citations_but_count_once_until_corrected(sessions):  # noqa: F811
    _, now, key = await seed(sessions)
    original = "Synthetic " + key + "x" * 8000
    seen = []
    for i, suffix in [(0, "10%"), (1, "10%"), (1, "15%")]:
        url = f"https://publisher{i}.example.com/{key}"
        async with sessions.begin() as db:
            source = await db.scalar(select(Source).where(Source.url == url))
            if source is None:
                source = Source(name="Publisher", url=url, external_account="", enabled=True)
                db.add(source)
                await db.flush()
            observation = await capture_item(
                db, source, url=url, title="Synthetic earnings", text=original + suffix,
                published_at=now, metadata={"copy_key": "untrusted"},
            )
            assert observation.metadata_json["copy_key"] != "untrusted"
            seen.append(observation.id)
        if len(seen) == 1:
            continue
        run_id = await publish_projection(sessions, cutoff=datetime.now(UTC))
        async with sessions() as db:
            projection = await db.get(ProjectionRun, run_id)
            event = next(
                e for e in projection.payload["events"]
                if any(o["id"] == observation.id for o in e["evidence"])
            )
            assert {o["id"] for o in event["evidence"]} == {seen[0], seen[-1]}
            if len(seen) == 2:
                assert event["independent_sources"] == 1
                assert event_text(event).startswith("Reprint")
            else:
                assert event["independent_sources"] == 2
                assert event_text(event).startswith("Corrected")


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["reprint", "unknown", "different_input", "revoked"])
async def test_reprint_rechecks_input_before_reusing_assessment(sessions, scenario):  # noqa: F811
    unknown = scenario == "unknown"
    ids, now, key = await seed(sessions)
    title, body = "Synthetic earnings", f"Revenue rose at {key}."
    url = f"https://mirror.example.com/{key}"
    async with sessions.begin() as db:
        event = await db.get(EventRevision, ids[0])
        event.event_key = event_key({}, url, title, body)
        original = await db.scalar(
            select(MarketObservation).join(EventEvidence)
            .where(EventEvidence.event_revision_id == event.id)
        )
        original.excerpt = body
    client = FakeClient(unknown=unknown)
    engine = service(sessions, client)
    assert await engine.assess(ids[0], now=now) == ("unknown" if unknown else "completed")
    async with sessions.begin() as db:
        source = Source(name="Mirror", url=url, external_account="", enabled=True)
        db.add(source)
        await db.flush()
        metadata = {"event_type": "other"} if scenario == "different_input" else {}
        mirror = await capture_item(
            db, source, url=url, title=title, text=body, published_at=now, metadata=metadata
        )
        revision = await db.scalar(
            select(EventRevision).join(EventEvidence)
            .where(EventEvidence.observation_id == mirror.id)
        )
        assert revision.prior_revision_id == ids[0]
        if scenario == "revoked":
            official = await db.get(Source, original.source_id)
            official.config = {}
    if scenario == "different_input":
        # The first call spent part of the budget. Changed requests still need a reservation.
        assert await engine.assess(revision.id) == "budget_exhausted"
        return
    if scenario == "revoked":
        assert await engine.assess(revision.id) == "ineligible"
        return
    assert await engine.assess(revision.id) == ("unknown" if unknown else "cached")
    assert client.calls == 1
    async with sessions() as db:
        prior = await db.scalar(
            select(EventAssessment).where(EventAssessment.event_revision_id == ids[0])
        )
        cached = await db.scalar(
            select(EventAssessment).where(EventAssessment.event_revision_id == revision.id)
        )
        if unknown:
            assert prior.reserved_usd > 0 and cached is None
        else:
            assert cached.result["reused_assessment_id"] == prior.id
            assert cached.cost_usd == cached.reserved_usd == 0
            assert cached.materiality == prior.materiality
            assert cached.input_payload == prior.input_payload


@pytest.mark.asyncio
async def test_concurrent_reservation_cache_and_explicit_unknown_reconciliation(sessions):  # noqa: F811
    ids, now, _ = await seed(sessions)
    client = FakeClient(unknown=True)
    engine = service(sessions, client)
    results = await asyncio.gather(*(engine.assess(i, now=now) for i in ids))
    assert sorted(results) == ["budget_exhausted", "unknown"]
    assert client.calls == 1
    async with sessions() as session:
        item = await session.scalar(
            select(EventAssessment).where(
                EventAssessment.event_revision_id.in_(ids),
                EventAssessment.status == "unknown",
            )
        )
        assessment_id, event_id = item.id, item.event_revision_id
        budget = await session.get(ResearchBudget, (now.strftime("%Y-%m"), "research"))
        assert budget.reserved_usd == Decimal("0.05") and budget.spent_usd == 0
    assert await engine.assess(event_id, now=now) == "unknown"
    await reconcile_assessment(
        sessions,  # noqa: F811
        assessment_id,
        settled_cost=Decimal("0.01"),
        request_id="verified-request",
        note="Synthetic invoice check",
    )
    assert await engine.assess(event_id, now=now) == "failed"
    assert client.calls == 1
    async with sessions() as session:
        budget = await session.get(ResearchBudget, (now.strftime("%Y-%m"), "research"))
        assert budget.reserved_usd == 0 and budget.spent_usd == Decimal("0.01")


@pytest.mark.asyncio
async def test_projection_freezes_cutoff_and_concurrent_publication(sessions):  # noqa: F811
    ids, now, key = await seed(sessions)
    client = FakeClient()
    engine = service(sessions, client)
    claimed = await asyncio.gather(*(engine.assess(ids[0], now=now) for _ in range(2)))
    assert claimed.count("completed") == 1
    assert set(claimed) <= {"completed", "assessing", "cached"}
    assert await engine.assess(ids[0], now=now) == "cached"
    assert client.calls == 1
    cutoff = datetime.now(UTC)
    published = await asyncio.gather(
        *(publish_projection(sessions, cutoff=cutoff) for _ in range(2))
    )
    assert published[0] == published[1]
    async with sessions() as session:
        run = await session.get(ProjectionRun, published[0])
        original = run.payload
        event = next(e for e in original["events"] if e["event_id"] == ids[0])
        assert event["materiality"] == 2.5
        assert event["review_eligible"] is True
        assert event["assessment_known_at"] and event["assessment_cost_usd"] >= 0
        assert original["coverage"]["gaps"]  # Four unconfigured feeds cannot imply full coverage.
    async with sessions.begin() as session:
        session.add(
            EventRevision(
                event_key=key + "0",
                revision=2,
                event_type="earnings",
                known_at=cutoff + timedelta(seconds=1),
                status="retracted",
            )
        )
    assert await publish_projection(sessions, cutoff=cutoff) == published[0]
    async with sessions() as session:
        assert (await session.get(ProjectionRun, published[0])).payload == original


@pytest.mark.asyncio
async def test_historical_events_are_not_scored_or_published_and_unassessed_live_events_are_visible(
    sessions,  # noqa: F811
    monkeypatch,
):  # noqa: F811
    from unittest.mock import AsyncMock

    ids, now, key = await seed(sessions)
    async with sessions.begin() as session:
        historical = await session.get(EventRevision, ids[0])
        historical.payload = {"historical_partial": True}
    client = FakeClient()
    engine = service(sessions, client)
    assert await engine.assess(ids[0], now=now) == "historical_backfill"
    assert client.calls == 0
    observed = []

    async def no_call(event_id, **kwargs):
        observed.append(event_id)
        return "disabled"

    monkeypatch.setattr(engine, "assess", AsyncMock(side_effect=no_call))
    await engine.process_once(limit=100)
    assert ids[0] not in observed
    assert ids[1] in observed
    cutoff = datetime.now(UTC)
    run_id = await publish_projection(sessions, cutoff=cutoff)
    async with sessions() as session:
        run = await session.get(ProjectionRun, run_id)
        assert ids[0] not in {event["event_id"] for event in run.payload["events"]}
        company = next(c for c in run.payload["companies"] if c["issuer_id"] == key)
        assert company["event_ids"] == [ids[1]]
        assert company["materiality"] is None
        assert not company["checked"]
        industry = next(g for g in run.payload["industries"] if g["industry"] == "Test")
        assert company in industry["companies"]
        assert industry["breadth"] is None


@pytest.mark.asyncio
async def test_versioned_theme_requires_live_evidence_and_separates_exposure(sessions):  # noqa: F811
    from news_agent.v2.models import Theme
    from news_agent.v2.theme_review import review, search

    ids, now, issuer = await seed(sessions)
    async with sessions.begin() as session:
        observation = await session.scalar(
            select(EventEvidence.observation_id).where(EventEvidence.event_revision_id == ids[1])
        )
        session.add(Theme(id=issuer, version=1, name="Earnings", definition="Review", known_at=now))
        await session.flush()
        row = await session.get(MarketObservation, observation)
        row.embedding = [1.0] + [0.0] * 1535
        row.embedding_model = "test"
        row.metadata_json = {**row.metadata_json, "embedding_at": now.isoformat()}
        await session.flush()
        matches = await search(session, "earnings", observation, now)
        assert any(r["observation"] == observation for r in matches)
        with pytest.raises(ValueError, match="current roster"):
            await review(
                session, issuer, 1, [observation], exposure={observation: "unverified"}, now=now
            )
        approved = await review(
            session, issuer, 1, [observation], exposure={observation: issuer}, now=now
        )
        assert approved["version"] == 2
        with pytest.raises(ValueError, match="latest"):
            await review(session, issuer, 1, [observation], exposure={}, now=now)
    run_id = await publish_projection(sessions, cutoff=datetime.now(UTC))
    async with sessions() as session:
        run = await session.get(ProjectionRun, run_id)
        theme = next(t for t in run.payload["themes"] if t["theme_id"] == issuer)
        assert theme["current_events"] == 1 and theme["growth"] is None
        assert theme["inferred_exposure"][0]["issuer_id"] == issuer
        assert all(c["materiality"] is None for c in run.payload["companies"])


async def test_publication_rechecks_scored_inputs_when_source_loses_approval(sessions):  # noqa: F811
    ids, started, _ = await seed(sessions)
    fake = FakeClient()
    assert await service(sessions, fake).assess(ids[0], now=started) == "completed"
    earlier = await publish_projection(sessions, cutoff=datetime.now(UTC))
    async with sessions.begin() as session:
        observation_id = await session.scalar(
            select(EventEvidence.observation_id).where(EventEvidence.event_revision_id == ids[0])
        )
        observation = await session.get(MarketObservation, observation_id)
        source = await session.get(Source, observation.source_id)
        source.config = {"research_enabled": False}
    later = await publish_projection(sessions, cutoff=datetime.now(UTC))
    async with sessions() as session:
        for run_id, expected in [(earlier, 2.5), (later, None)]:
            run = await session.get(ProjectionRun, run_id)
            event = next(e for e in run.payload["events"] if e["event_id"] == ids[0])
            assert event["materiality"] == expected
            assert event["review_eligible"] == (expected is not None)
            assert bool(event["assessment_id"]) == (expected is not None)
    assert fake.calls == 1


async def test_withdrawal_round_trip_preserves_previous_window(sessions):  # noqa: F811
    from news_agent.v2.replay import replay
    from news_agent.v2.replay_export import export_replay

    ids, published, key = await seed(sessions)
    cutoffs, run_id = [], None
    for withdrawn in [False, True]:
        async with sessions.begin() as db:
            observation_id = await db.scalar(
                select(EventEvidence.observation_id).where(
                    EventEvidence.event_revision_id == ids[0]
                )
            )
            observation = await db.get(MarketObservation, observation_id)
            source = await db.get(Source, observation.source_id)
            await capture_item(
                db, source, url=f"https://www.sec.gov/Archives/edgar/data/1/{key}/test.htm",
                title="Synthetic restatement", text="Synthetic test release " + key,
                published_at=published, metadata={"withdrawn": withdrawn, "release_id": key},
            )
        cutoffs.append(datetime.now(UTC))
        run_id = await publish_projection(sessions, cutoff=cutoffs[-1], previous_run_id=run_id)
    data = await export_replay(sessions, start=cutoffs[0], end=cutoffs[1])
    first, second = replay(data, strategies=("published",))["days"]
    assert first["corrections"] == []
    assert second["run_id"] == run_id
    assert second["window_start"] == first["cutoff"]
    assert second["corrections"][0]["status"] == "withdrawn"
    assert not second["rankings"]["published"]["items"]
