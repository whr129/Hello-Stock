"""Isolated PostgreSQL full-flow checks with simulated Decisions and Telegram."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from pydantic import SecretStr
from sqlalchemy import delete, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401

from news_agent.alerts.collector import FastNewsCollector
from news_agent.alerts.decision import JevDecision, JevError, JevUsage
from news_agent.alerts.delivery import MarketAlertDispatcher
from news_agent.alerts.openai_decision import OPENAI_DECISION_PROMPT_VERSION
from news_agent.alerts.service import MarketAlertService
from news_agent.alerts.storage import AlertRepository, MarketAlertDecision, MarketAlertDelivery
from news_agent.ingestion.dedupe import content_hash
from news_agent.ingestion.providers import NormalizedIngestItem
from news_agent.settings import Settings
from news_agent.storage.models import Article, Source, User
from news_agent.storage.repositories import ArticleRepository

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL alerts test URL required")


@pytest_asyncio.fixture
async def flow(sessions):  # noqa: F811 - imported shared pytest fixture
    now = datetime.now(UTC)
    identity = uuid4().hex
    url = f"https://example.com/{identity}"
    settings = Settings(
        _env_file=None,
        openrouter_api_key="fictional-test-key",
        telegram_bot_token="000:fake-token",
        market_alert_strict_sources=False,  # Synthetic global RSS, outside the official list.
        market_alerts_enabled=True,
        market_alert_shadow_mode=False,
        market_alert_chat_id=123,
        default_source_pack_enabled=False,
        market_universe_symbols="NVDA",
        market_alert_quiet_start="",
        market_alert_quiet_end="",
    )
    async with sessions.begin() as session:
        source = Source(
            name="Synthetic IR",
            url=url,
            external_account=url,
            provider="rss",
            owner_user_id=None,
            category="company_ir",
            enabled=True,
            trust_score=0.95,
            config={"alert_enabled": True, "primary_source": True},
            field_mapping={},
        )
        session.add(source)
        await session.flush()
        source_id = source.id

    class Provider:
        def fetch_items(self, source, timeout_seconds):
            if source.id != source_id:
                return []
            return [
                NormalizedIngestItem(
                    identity,
                    url + "/story",
                    "Nvidia cuts annual revenue guidance after factory closure",
                    "Synthetic test: NVDA reduced its revenue forecast after a factory closure.",
                    now,
                    None,
                    {},
                    "rss",
                    url,
                    {"tickers": ["NVDA"]},
                )
            ]

    registry = SimpleNamespace(get=lambda provider: Provider())
    judgment = JevDecision(
        delivery="immediate_alert",
        confidence=0.98,
        materiality=2.0,
        event_type="guidance",
        reason_code="material_new_event",
        sentiments={"NVDA": "negative"},
        model="typesafe/jev-1.14",
        usage=JevUsage(input_tokens=100, output_tokens=0, cost=0.00001),
        probabilities={},
        attempts=1,
    )
    client = SimpleNamespace(assess=AsyncMock(return_value=judgment))
    service = MarketAlertService(sessions, settings, client, started_at=now)
    sent = []

    class Bot:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send_message(self, **kwargs):
            sent.append(kwargs)
            return SimpleNamespace(message_id=len(sent))

    collector = FastNewsCollector(sessions, settings, registry)
    dispatcher = MarketAlertDispatcher(sessions, settings, bot_factory=Bot)
    try:
        result = await collector.collect_once(now)
        assert result["saved"] == 1
        # The Docker database and test runner can straddle the freshness cutoff.
        # Pin the synthetic first observation to the collector's injected clock.
        async with sessions.begin() as session:
            seed = await session.scalar(select(Article).where(Article.url == url + "/story"))
            seed.created_at = seed.updated_at = now
        yield SimpleNamespace(
            sessions=sessions,
            settings=settings,
            client=client,
            service=service,
            dispatcher=dispatcher,
            sent=sent,
            judgment=judgment,
            now=now,
            collector=collector,
            url=url,
        )
    finally:
        await service.aclose()
        async with sessions.begin() as session:
            await session.execute(delete(Article).where(Article.source_id == source_id))
            await session.execute(delete(Source).where(Source.id == source_id))


@pytest.mark.asyncio
async def test_fresh_ingestion_decision_delivery_daily_context_and_poll_dedup(flow):
    first = await flow.service.process_once()
    assert first["queued"] == 1
    assert flow.client.assess.await_count == 1
    await flow.service.process_once()
    assert flow.client.assess.await_count == 1
    assert await flow.dispatcher.dispatch_once() == 1
    assert await flow.dispatcher.dispatch_once() == 0
    assert len(flow.sent) == 1
    assert flow.sent[0]["chat_id"] == 123
    assert flow.url + "/story" in flow.sent[0]["text"]
    context = await flow.service.report_context(datetime.now(UTC), ticker="NVDA")
    assert flow.url + "/story" in context
    async with flow.sessions() as session:
        decisions = (await session.scalars(select(MarketAlertDecision))).all()
        deliveries = (await session.scalars(select(MarketAlertDelivery))).all()
        assert len(decisions) == len(deliveries) == 1
        assert decisions[0].status == "completed"
        assert deliveries[0].status == "delivered"


@pytest.mark.parametrize("legacy", [False, True])
async def test_mirror_keeps_both_audit_rows_without_new_revision_payment_or_alert(flow, legacy):
    from news_agent.alerts.storage import MarketAlertEvent

    assert (await flow.service.process_once())["queued"] == 1
    assert await flow.dispatcher.dispatch_once() == 1
    mirror_url = "https://mirror.example/" + uuid4().hex
    async with flow.sessions.begin() as session:
        if legacy:
            event = (await session.scalars(select(MarketAlertEvent))).one()
            event.revision_key = "old-url-specific-digest"
            event.revision_history = [event.revision_key]
            event.evidence = [
                {key: value for key, value in row.items() if key != "copy_key"}
                for row in event.evidence
            ]
        original = await session.scalar(select(Article).where(Article.url == flow.url + "/story"))
        mirror = Source(
            url=mirror_url, name="Wire mirror", external_account=mirror_url, trust_score=0.99
        )
        session.add(mirror)
        await session.flush()
        mirror_id = mirror.id
        mirrored, saved = await ArticleRepository(session).upsert_article(
            source_id=mirror_id,
            url=mirror_url + "/story",
            title=original.title,
            extracted_text=original.extracted_text,
            content_hash=content_hash(original.title, original.extracted_text, mirror_url),
            published_at=original.published_at,
            category=original.category,
            related_tickers=original.related_tickers,
        )
        # Both timestamps come from PostgreSQL. The test runner's clock may be ahead.
        assert saved and original.updated_at < mirrored.updated_at
        flow.service.started_at = mirrored.updated_at
    try:
        result = await flow.service.process_once(now=max(datetime.now(UTC), mirrored.created_at))
        assert result["evidence"] == 1  # Only the new mirror.
        assert flow.client.assess.await_count == 1
        assert await flow.dispatcher.dispatch_once() == 0
        context = await flow.service.report_context(datetime.now(UTC))
        assert flow.url + "/story" in context and mirror_url not in context
        async with flow.sessions() as session:
            event = (await session.scalars(select(MarketAlertEvent))).one()
            assert event.revision == 1 and len(event.revision_history) == 1
            assert {item["url"] for item in event.evidence} == {
                flow.url + "/story", mirror_url + "/story",
            }
            assert len((await session.scalars(select(MarketAlertDecision))).all()) == 1
    finally:
        async with flow.sessions.begin() as session:
            await session.execute(delete(Article).where(Article.source_id == mirror_id))
            await session.execute(delete(Source).where(Source.id == mirror_id))


@pytest.mark.parametrize("sent", [False, True])
async def test_timestamp_only_revisions_do_not_buy_decisions_or_renew_alerts(flow, sent):
    assert (await flow.service.process_once())["queued"] == 1
    if sent:
        assert await flow.dispatcher.dispatch_once() == 1
    async with flow.sessions.begin() as session:
        first = (await session.scalars(select(MarketAlertDecision))).one()
        first.input_digest = "previous-release-metadata-digest"
        original_input = first.input_payload

    for seconds in (1, 2, 3):
        async with flow.sessions.begin() as session:
            article = await session.scalar(select(Article).where(
                Article.url == flow.url + "/story"
            ))
            _, changed = await ArticleRepository(session).upsert_article(
                source_id=article.source_id, url=article.url, title=article.title,
                content_hash=article.content_hash, extracted_text=article.extracted_text,
                category=article.category, related_tickers=article.related_tickers,
                published_at=flow.now - timedelta(seconds=seconds),
            )
            assert changed and article.revision == seconds + 1
        await flow.service.process_once()
        assert flow.client.assess.await_count == 1
        if sent:
            assert await flow.dispatcher.dispatch_once() == 0

    async with flow.sessions() as session:
        decisions = (await session.scalars(select(MarketAlertDecision))).all()
        assert len(decisions) == 1 and decisions[0].input_payload == original_input
        delivery = (await session.scalars(select(MarketAlertDelivery))).one()
        assert delivery.status == ("delivered" if sent else "pending")
        assert delivery.expires_at == flow.now + timedelta(
            minutes=flow.settings.market_alert_max_age_minutes
        )
    if not sent:
        assert await flow.dispatcher.dispatch_once() == 1

    async with flow.sessions.begin() as session:
        article = await session.scalar(select(Article).where(
            Article.url == flow.url + "/story"
        ))
        _, changed = await ArticleRepository(session).upsert_article(
            source_id=article.source_id, url=article.url, title=article.title,
            content_hash="substantive-correction",
            extracted_text="The issuer corrects its forecast reduction from 20% to 80%.",
            category=article.category, related_tickers=article.related_tickers,
            published_at=article.published_at,
        )
        assert changed
    assert (await flow.service.process_once())["queued"] == 1
    assert flow.client.assess.await_count == 2
    assert await flow.dispatcher.dispatch_once() == 1
    assert len(flow.sent) == 2


@pytest.mark.parametrize("private_first", [False, True])
async def test_same_url_keeps_private_and_issuer_evidence_separate(flow, private_first):
    async with flow.sessions() as session:
        user = User(telegram_user_id=uuid4().int % 10**12)
        session.add(user)
        await session.flush()
        private = Source(
            name="Personal feed", url="https://example.org/" + uuid4().hex,
            external_account="personal", owner_user_id=user.id,
        )
        session.add(private)
        await session.flush()
        issuer = await session.scalar(select(Source).where(Source.url == flow.url))
        public_record = dict(
            source_id=issuer.id, title="Nvidia earnings", content_hash="public",
            published_at=flow.now, extracted_text="Synthetic issuer statement",
            provider_metadata={"provider_key": "issuer-entry"},
        )
        private_record = dict(
            source_id=private.id, title="Private note on NVDA", content_hash="private",
            published_at=None, extracted_text="Synthetic private commentary",
            provider_metadata={"provider_key": "personal-entry", "personal": True},
        )
        url = flow.url + "/shared"
        repo = ArticleRepository(session)
        records = [private_record, public_record]
        if not private_first:
            records.reverse()
        for values in records:
            _, created = await repo.upsert_article(url=url, category="markets", **values)
            assert created
        rows = {
            a.source_id: a for a in await session.scalars(select(Article).where(Article.url == url))
        }
        assert set(rows) == {issuer.id, private.id}
        assert rows[private.id].published_at is None
        assert rows[issuer.id].provider_metadata == public_record["provider_metadata"]
        correction = {**private_record, "published_at": flow.now, "title": "New personal note"}
        revised, _ = await repo.upsert_article(url=url, category="markets", **correction)
        assert revised.id == rows[private.id].id and revised.revision == 2
        assert rows[issuer.id].revision == 1
        items = await flow.service._articles(
            session, since=flow.now - timedelta(minutes=30), now=datetime.now(UTC)
        )
        (item,) = (row for row in items if row.url == url)
        assert item.text == public_record["extracted_text"]
        assert item.primary_source and item.trust_score == issuer.trust_score


async def test_legacy_evidence_needs_a_fresh_single_source_observation(flow):
    await flow.service.process_once()
    async with flow.sessions.begin() as session:
        item = await session.scalar(select(Article).where(Article.url == flow.url + "/story"))
        item.source_verified = False
        item.author = "Unverified"
        item.provider_metadata = {"provider_key": "unknown", "private": True}
    assert await flow.dispatcher.dispatch_once() == 0
    assert flow.url not in await flow.service.report_context(datetime.now(UTC))
    async with flow.sessions() as session:
        assert not await flow.service._articles(session, since=flow.now, now=datetime.now(UTC))
        from news_agent.storage.repositories import MarketMentionRepository

        articles = ArticleRepository(session)
        assert item.id not in {a.id for a in await articles.list_without_embeddings(limit=500)}
        assert item.id not in {a.id for a in await articles.list_without_summaries(limit=500)}
        rows = await MarketMentionRepository(session).list_articles_for_extraction(limit=500)
        assert item.id not in {a.id for a, _ in rows}
        refreshed, changed = await articles.upsert_article(
            source_id=item.source_id, url=item.url, category=item.category,
            title=item.title, content_hash=item.content_hash,
        )
        assert changed and refreshed.source_verified and refreshed.revision == 2
        assert refreshed.author is refreshed.extracted_text is refreshed.published_at is None
        assert not refreshed.provider_metadata and not refreshed.related_tickers


async def test_queued_evidence_is_rechecked_before_spending(flow):
    flow.client.assess.side_effect = JevError("temporarily_unavailable", retryable=True)
    await flow.service.process_once()
    async with flow.sessions.begin() as session:
        source = await session.scalar(select(Source).where(Source.url == flow.url))
        source.enabled = False
        decision = await session.scalar(select(MarketAlertDecision))
        decision.next_attempt_at = None
    assert (await flow.service.process_once())["superseded_evidence"] == 1
    assert flow.client.assess.await_count == 1
    assert await flow.dispatcher.dispatch_once() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("shadow", [True, False])
async def test_openai_decision_respects_shadow_mode_and_survives_outbox_recheck(flow, shadow):
    settings = flow.settings.model_copy(update={
        "market_alert_decision_provider": "openai",
        "market_alert_shadow_mode": shadow,
        "openai_api_key": "fake-openai-key",
        "openrouter_api_key": SecretStr(""),
    })
    flow.client.assess.return_value = flow.judgment.model_copy(update={
        "provider": "openai",
        "model": "gpt-6-luna",
        "request_id": "req_synthetic",
        "prompt_version": OPENAI_DECISION_PROMPT_VERSION,
    })
    service = MarketAlertService(flow.sessions, settings, flow.client, started_at=flow.now)
    assert (await service.process_once())["immediate_alert" if shadow else "queued"] == 1
    async with flow.sessions() as session:
        decision = (await session.scalars(select(MarketAlertDecision))).one()
        assert decision.result["judgment"]["provider"] == "openai"
        assert decision.result["judgment"]["request_id"] == "req_synthetic"
        assert decision.model_revision.startswith("openai:")
    assert await flow.dispatcher.dispatch_once() == int(not shadow)
    assert await flow.dispatcher.dispatch_once() == 0
    assert len(flow.sent) == int(not shadow)


@pytest.mark.asyncio
async def test_switching_provider_keeps_existing_alert_idempotency(flow):
    await flow.service.process_once()
    assert await flow.dispatcher.dispatch_once() == 1
    settings = flow.settings.model_copy(update={
        "market_alert_decision_provider": "openai", "openai_api_key": "fake-openai-key"
    })
    flow.client.assess.return_value = flow.judgment.model_copy(update={
        "provider": "openai",
        "model": "gpt-6-luna",
        "prompt_version": OPENAI_DECISION_PROMPT_VERSION,
    })
    service = MarketAlertService(flow.sessions, settings, flow.client, started_at=flow.now)
    await service.process_once()
    assert await flow.dispatcher.dispatch_once() == 0
    assert len(flow.sent) == 1
    async with flow.sessions() as session:
        decisions = (await session.scalars(select(MarketAlertDecision))).all()
        assert {row.result["judgment"]["provider"] for row in decisions} == {"jev", "openai"}


@pytest.mark.asyncio
@pytest.mark.parametrize("choice", ["daily_report", "ignore"])
async def test_nonurgent_jev_routes_do_not_send(flow, choice):
    flow.client.assess.return_value = flow.judgment.model_copy(update={"delivery": choice})
    await flow.service.process_once()
    assert await flow.dispatcher.dispatch_once() == 0
    assert not flow.sent
    async with flow.sessions() as session:
        decision = (await session.scalars(select(MarketAlertDecision))).one()
        assert decision.delivery_choice == choice
        assert not (await session.scalars(select(MarketAlertDelivery))).all()
    context = await flow.service.report_context(datetime.now(UTC))
    assert (flow.url + "/story" in context) == (choice == "daily_report")


@pytest.mark.asyncio
async def test_shadow_persists_decision_without_outbox(flow):
    flow.service.policy = flow.service.policy.model_copy(update={"shadow_mode": True})
    await flow.service.process_once()
    async with flow.sessions() as session:
        decision = (await session.scalars(select(MarketAlertDecision))).one()
        assert decision.status == "completed"
        assert decision.result["guard"]["reason"] == "shadow_mode"
        assert decision.result["shadow_guard"] == {"allowed": True, "reason": "allowed"}
        assert not (await session.scalars(select(MarketAlertDelivery))).all()
    assert await flow.dispatcher.dispatch_once() == 0


@pytest.mark.asyncio
async def test_auth_failure_stops_retries_and_rotation_preserves_audit(flow):
    flow.client.assess.side_effect = JevError("authentication", status_code=401)
    await flow.service.process_once()
    await flow.service.process_once()
    assert flow.client.assess.await_count == 1
    rotated_settings = flow.settings.model_copy(
        update={"openrouter_api_key": SecretStr("rotated-fake")}
    )
    replacement = SimpleNamespace(assess=AsyncMock(return_value=flow.judgment))
    restarted = MarketAlertService(
        flow.sessions,
        rotated_settings,
        replacement,
        started_at=datetime.now(UTC) + timedelta(seconds=1),
    )
    await restarted.process_once()
    assert replacement.assess.await_count == 1
    async with flow.sessions() as session:
        decisions = (await session.scalars(select(MarketAlertDecision))).all()
        assert sorted(row.status for row in decisions) == ["blocked", "completed"]
        assert len({row.model_revision for row in decisions}) == 2
        assert (
            next(row for row in decisions if row.status == "blocked").last_error == "authentication"
        )


@pytest.mark.asyncio
async def test_monthly_budget_exhaustion_prevents_provider_request(flow):
    flow.service.settings = flow.settings.model_copy(update={"jev_monthly_budget_usd": 0})
    result = await flow.service.process_once()
    assert result["budget_exhausted"] == 1
    flow.client.assess.assert_not_awaited()
    assert await flow.dispatcher.dispatch_once() == 0


@pytest.mark.asyncio
async def test_existing_daily_destination_is_used_without_alert_override(flow):
    settings = flow.settings.model_copy(
        update={"market_alert_chat_id": 0, "daily_research_report_chat_id": 456}
    )
    service = MarketAlertService(flow.sessions, settings, flow.client, started_at=flow.now)
    await service.process_once()
    assert service.policy.chat_id == 456
    async with flow.sessions() as session:
        delivery = (await session.scalars(select(MarketAlertDelivery))).one()
        assert delivery.destination == 456
    dispatcher = MarketAlertDispatcher(
        flow.sessions, settings, bot_factory=flow.dispatcher.bot_factory
    )
    assert await dispatcher.dispatch_once() == 1
    assert flow.sent[0]["chat_id"] == 456


@pytest.mark.asyncio
async def test_exhausted_and_delayed_backlog_cannot_starve_new_decisions(flow):
    now = datetime.now(UTC)
    async with flow.sessions.begin() as session:
        event = await AlertRepository(session).register_event(
            "unrelated-backlog",
            scope="BACKLOG",
            event_type="other",
            tickers=[],
            evidence=[],
            payload={},
            revision_key="one",
            now=now,
        )
        for index in range(120):
            session.add(
                MarketAlertDecision(
                    event_id=event.id,
                    event_revision=1,
                    input_digest=f"backlog-{index}",
                    kind="shock",
                    model_revision=flow.service.revision,
                    input_payload={},
                    result={},
                    status="failed",
                    attempts=3 if index < 60 else 1,
                    next_attempt_at=None if index < 60 else now + timedelta(hours=1),
                    created_at=now - timedelta(minutes=2),
                )
            )
    result = await flow.service.process_once()
    assert result["queued"] == 1
    assert flow.client.assess.await_count == 1


@pytest.mark.asyncio
async def test_report_context_keeps_routed_events_and_latest_distinct_sentiment_series(flow):
    from news_agent.alerts.sentiment import aggregate_windows
    from news_agent.alerts.storage import MarketSentimentSnapshot

    flow.client.assess.return_value = flow.judgment.model_copy(update={"delivery": "daily_report"})
    await flow.service.process_once()
    now = datetime.now(UTC)
    async with flow.sessions.begin() as session:
        routed = (await session.scalars(select(MarketAlertDecision))).one()
        routed.created_at = now - timedelta(minutes=5)
        for index in range(110):
            session.add(
                MarketAlertDecision(
                    event_id=routed.event_id,
                    event_revision=1,
                    input_digest=f"ignored-{index}",
                    kind="shock",
                    model_revision="test-ignored",
                    input_payload={},
                    result={},
                    status="completed",
                    delivery_choice="ignore",
                    attempts=1,
                    created_at=now - timedelta(minutes=1),
                )
            )
            stamp = now - timedelta(seconds=index)
            windows = aggregate_windows(
                [], ticker="NVDA", provider="synthetic", model_version="test", as_of=stamp
            )
            session.add(
                MarketSentimentSnapshot(
                    ticker="NVDA",
                    provider="synthetic",
                    model_revision="test",
                    as_of=stamp,
                    watermark=windows.watermark,
                    windows=windows.model_dump(mode="json"),
                    state={},
                    gaps=["insufficient_coverage"],
                )
            )
        older = now - timedelta(minutes=3)
        windows = aggregate_windows(
            [], ticker="OTHER", provider="synthetic", model_version="test", as_of=older
        )
        session.add(
            MarketSentimentSnapshot(
                ticker="OTHER",
                provider="synthetic",
                model_revision="test",
                as_of=older,
                watermark=windows.watermark,
                windows=windows.model_dump(mode="json"),
                state={},
                gaps=["insufficient_coverage"],
            )
        )
    context = await flow.service.report_context(now)
    assert flow.url + "/story" in context
    assert "OTHER synthetic/test" in context
    assert context.count("NVDA synthetic/test") == 1


async def test_slow_batch_claims_stay_fresh_during_concurrent_recovery(flow, monkeypatch):
    from news_agent.alerts import service
    from news_agent.alerts.evidence import ArticleEvidence

    start = datetime.now(UTC)
    elapsed = 0
    remaining = []
    original_claim = AlertRepository.claim_decision

    async def measure_claim(repo, *args, **kwargs):
        row = await original_claim(repo, *args, **kwargs)
        if row:
            clock = start + timedelta(seconds=elapsed)
            remaining.append((row.lease_expires_at - clock).total_seconds())
        return row

    async def prepare_batch(db, event, now):
        repo = AlertRepository(db)
        state = flow.service._state([ArticleEvidence.model_validate(event.evidence[0])])
        for i in range(26):
            await repo.prepare_decision(
                event.id, input_digest=f"batch-{i}", kind="shock",
                model_revision=flow.service.revision,
                input_payload={"state": state, "tickers": ["NVDA"]}, now=now,
            )

    async def assess(*args, **kwargs):
        nonlocal elapsed
        elapsed += 5
        async with flow.sessions.begin() as db:
            counts = await AlertRepository(db).recover_expired(
                now=start + timedelta(seconds=elapsed)
            )
            assert counts["decisions"] == 0
        return flow.judgment.model_copy(update={"delivery": "ignore"})

    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: elapsed))
    monkeypatch.setattr(flow.service, "_prepare_event_decision", prepare_batch)
    monkeypatch.setattr(AlertRepository, "claim_decision", measure_claim)
    flow.client.assess.side_effect = assess
    assert (await flow.service.process_once(now=start))["ignore"] == 26
    assert remaining == [flow.settings.market_alert_lease_seconds] * 26
    async with flow.sessions() as db:
        completed = await db.scalars(select(MarketAlertDecision.completed_at))
        assert max(completed) == start + timedelta(seconds=130)


@pytest.mark.parametrize(
    "prior", ["pending", "delivered", "retry", "unknown", "sending", "partial"]
)
async def test_same_url_content_correction_respects_prior_delivery_state(flow, prior):
    from news_agent.alerts.storage import MarketAlertEvent

    await flow.service.process_once()
    if prior == "delivered":
        assert await flow.dispatcher.dispatch_once() == 1
    elif prior != "pending":
        async with flow.sessions.begin() as session:
            delivery = await session.scalar(select(MarketAlertDelivery))
            delivery.status = "failed" if prior in {"partial", "retry"} else prior
            delivery.attempts = 1
            if prior == "partial":
                delivery.chunks = ["accepted", "remaining"]
                delivery.chunks_sent, delivery.message_ids = 1, [100]
            if prior in {"partial", "retry"}:
                delivery.next_attempt_at = datetime.now(UTC) + timedelta(minutes=2)
                delivery.last_error = "telegram_rate_limited"
            if prior == "sending":
                delivery.lease_expires_at = datetime.now(UTC) + timedelta(minutes=2)
    restarted_at = datetime.now(UTC)
    async with flow.sessions.begin() as session:
        original = (
            await session.scalars(select(Article).where(Article.url == flow.url + "/story"))
        ).one()
        published = original.published_at
        old_title = original.title
        changed, saved = await ArticleRepository(session).upsert_article(
            source_id=original.source_id,
            url=original.url,
            title="Correction: Nvidia cuts annual revenue guidance by 80% after factory closure",
            extracted_text=(
                "The issuer corrects the earlier 20% reduction to an 80% revenue cut; "
                "this is a substantive new disclosure."
            ),
            content_hash="corrected-hash",
            category=original.category,
            published_at=published,
            related_tickers=["NVDA"],
            provider_metadata=original.provider_metadata,
        )
        assert saved and changed.id == original.id and changed.revision == 2
        assert changed.published_at == published
        assert changed.created_at < restarted_at <= changed.updated_at
    replacement = SimpleNamespace(assess=AsyncMock(return_value=flow.judgment))
    service = MarketAlertService(flow.sessions, flow.settings, replacement, started_at=restarted_at)
    outcome = await service.process_once()
    assert replacement.assess.await_count == 1
    state = replacement.assess.call_args.args[0]
    assert state["event_revision"] == 2
    status = "failed" if prior in {"partial", "retry"} else prior
    assert state["delivery_history"][0]["status"] == status
    if prior in {"unknown", "sending", "partial"}:
        assert "queued" not in outcome
        assert await flow.dispatcher.dispatch_once() == 0
        async with flow.sessions() as session:
            saved = (await session.scalars(select(MarketAlertDelivery))).one()
            assert saved.status == status
            assert saved.message_ids == ([100] if prior == "partial" else [])
            decision = await session.scalar(
                select(MarketAlertDecision).where(MarketAlertDecision.event_revision == 2)
            )
            assert decision.result["guard"]["reason"] == "unresolved_delivery"
        return
    assert outcome["queued"] == 1
    if prior != "delivered":
        async with flow.sessions.begin() as session:
            original, correction = (
                await session.scalars(select(MarketAlertDelivery).order_by(MarketAlertDelivery.id))
            ).all()
            assert original.status == "expired" and original.last_error == "superseded_event"
            assert correction.revision == 2 and correction.status == "pending"
            if prior == "retry":
                assert correction.next_attempt_at == delivery.next_attempt_at
                assert await flow.dispatcher.dispatch_once() == 0
                correction.next_attempt_at = None
    assert await flow.dispatcher.dispatch_once() == 1
    assert await flow.dispatcher.dispatch_once() == 0
    assert len(flow.sent) == (2 if prior == "delivered" else 1)
    corrected_title = "Correction: Nvidia cuts annual revenue guidance by 80% after factory closure"
    assert corrected_title in flow.sent[-1]["text"]
    assert old_title not in flow.sent[-1]["text"]
    assert len(state["evidence"]) == 1 and state["evidence"][0]["revision"] == 2
    context = await service.report_context(datetime.now(UTC))
    assert corrected_title in context and old_title not in context
    await service.process_once()
    assert replacement.assess.await_count == 1
    async with flow.sessions() as session:
        events = (await session.scalars(select(MarketAlertEvent))).all()
        assert len(events) == 1 and events[0].revision == 2
        assert {item["revision"] for item in events[0].evidence} == {1, 2}
        decisions = (await session.scalars(select(MarketAlertDecision))).all()
        assert len(decisions) == 2
        assert {item.result["guard"]["reason"] for item in decisions} == (
            {"allowed", "telegram_rate_limited"} if prior == "retry" else {"allowed"}
        )


@pytest.mark.asyncio
async def test_ignored_fabricated_negative_tone_stays_audited_but_not_in_aggregate_or_report(flow):
    from news_agent.alerts.storage import MarketSentimentSnapshot

    flow.client.assess.return_value = flow.judgment.model_copy(
        update={"delivery": "ignore", "reason_code": "insufficient_evidence"}
    )
    await flow.service.process_once()
    await flow.service.process_once()
    async with flow.sessions() as session:
        decision = (await session.scalars(select(MarketAlertDecision))).one()
        assert decision.result["judgment"]["sentiments"] == {"NVDA": "negative"}
        assert not (
            await session.scalars(
                select(MarketSentimentSnapshot).where(MarketSentimentSnapshot.provider == "jev")
            )
        ).all()
    assert flow.url + "/story" not in await flow.service.report_context(datetime.now(UTC))
    assert await flow.dispatcher.dispatch_once() == 0


@pytest.mark.asyncio
async def test_queued_original_expires_after_same_url_retraction_ignored_by_jev(flow):
    from news_agent.alerts.storage import MarketAlertEvent

    await flow.service.process_once()
    assert not flow.sent
    async with flow.sessions.begin() as session:
        article = (
            await session.scalars(select(Article).where(Article.url == flow.url + "/story"))
        ).one()
        original_title = article.title
        await ArticleRepository(session).upsert_article(
            source_id=article.source_id,
            url=article.url,
            title="Retraction: Nvidia guidance-cut announcement was published in error",
            extracted_text=(
                "The issuer withdraws the guidance-cut announcement as erroneous. "
                "No actual guidance change occurred."
            ),
            content_hash="retracted-hash",
            category=article.category,
            published_at=article.published_at,
            related_tickers=["NVDA"],
            provider_metadata=article.provider_metadata,
        )
    flow.client.assess.return_value = flow.judgment.model_copy(
        update={"delivery": "ignore", "reason_code": "insufficient_evidence"}
    )
    await flow.service.process_once()
    assert flow.client.assess.await_count == 2
    assert await flow.dispatcher.dispatch_once() == 0
    assert not flow.sent
    context = await flow.service.report_context(datetime.now(UTC))
    assert original_title not in context
    async with flow.sessions() as session:
        deliveries = (await session.scalars(select(MarketAlertDelivery))).all()
        assert len(deliveries) == 1 and deliveries[0].status == "expired"
        decisions = (await session.scalars(select(MarketAlertDecision))).all()
        assert len(decisions) == 2
        assert {row.delivery_choice for row in decisions} == {"ignore", "immediate_alert"}
        events = (await session.scalars(select(MarketAlertEvent))).all()
        assert len(events) == 1
        assert {row["revision"] for row in events[0].evidence} == {1, 2}
        from news_agent.alerts.storage import MarketSentimentSnapshot

        snapshots = (
            await session.scalars(
                select(MarketSentimentSnapshot)
                .where(MarketSentimentSnapshot.provider == "jev")
                .order_by(MarketSentimentSnapshot.as_of.desc())
            )
        ).all()
        assert snapshots and snapshots[0].windows["current"]["story_count"] == 0
