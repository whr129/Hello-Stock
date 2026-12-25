from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from news_agent.alerts.storage import (
    AlertRepository,
    DeliveryRequest,
    MarketAlertBudget,
    MarketAlertDecision,
    MarketAlertDelivery,
    MarketAlertEvent,
    MarketSentimentSnapshot,
    StaleClaimError,
)

NOW = datetime(2026, 10, 30, 18, tzinfo=UTC)
TOKEN = "owned-lease"
ALERT_MODELS = (
    MarketAlertEvent,
    MarketAlertDecision,
    MarketAlertDelivery,
    MarketAlertBudget,
    MarketSentimentSnapshot,
)


def result(item=None, *, items=(), rowcount=0):
    return Mock(
        scalar_one=Mock(return_value=item),
        scalar_one_or_none=Mock(return_value=item),
        scalars=Mock(return_value=list(items)),
        rowcount=rowcount,
    )


def session_for(*results):
    return SimpleNamespace(
        execute=AsyncMock(side_effect=list(results)),
        flush=AsyncMock(),
        commit=AsyncMock(),
        get=AsyncMock(),
    )


def decision(**overrides):
    values = {
        "id": 7,
        "event_id": 2,
        "event_revision": 1,
        "status": "assessing",
        "attempts": 1,
        "lease_token": TOKEN,
        "lease_expires_at": NOW + timedelta(minutes=2),
        "reserved_usd": Decimal("0"),
        "cost_usd": Decimal("0"),
        "budget_month": None,
    }
    return MarketAlertDecision(**(values | overrides))


def delivery(**overrides):
    values = {
        "id": 9,
        "event_id": 2,
        "decision_id": 7,
        "revision": 1,
        "status": "sending",
        "attempts": 1,
        "lease_token": TOKEN,
        "lease_expires_at": NOW + timedelta(minutes=2),
        "chunks": ["first", "second"],
        "chunks_sent": 0,
        "message_ids": [],
    }
    return MarketAlertDelivery(**(values | overrides))


def sql(statement):
    return str(statement.compile(dialect=postgresql.dialect()))


@pytest.mark.asyncio
async def test_reservation_counts_spend_and_inflight_across_workers() -> None:
    item = decision()
    budget = MarketAlertBudget(
        month="2026-10", spent_usd=Decimal("4.97"), reserved_usd=Decimal("0.02")
    )
    session = session_for(result(item), result(), result(budget))

    allowed = await AlertRepository(session).reserve_budget(
        item.id, TOKEN, amount_usd="0.025", monthly_limit_usd="5", now=NOW
    )

    assert allowed is False
    assert item.reserved_usd == 0
    assert budget.reserved_usd == Decimal("0.02")
    assert "FOR UPDATE" in sql(session.execute.call_args_list[0].args[0])
    assert "FOR UPDATE" in sql(session.execute.call_args_list[2].args[0])
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_reservation_is_idempotent_for_same_owned_attempt() -> None:
    item = decision()
    budget = MarketAlertBudget(month="2026-10", spent_usd=Decimal("1"), reserved_usd=Decimal("0"))
    session = session_for(result(item), result(), result(budget), result(item))
    repository = AlertRepository(session)

    for _ in range(2):
        assert await repository.reserve_budget(
            item.id, TOKEN, amount_usd="0.025", monthly_limit_usd="5", now=NOW
        )

    assert budget.reserved_usd == Decimal("0.025")
    assert item.reserved_usd == Decimal("0.025")
    assert item.budget_month == "2026-10"


@pytest.mark.asyncio
@pytest.mark.parametrize("amount", ["-1", "NaN", "Infinity", "0"])
async def test_invalid_reservation_amount_never_touches_database(amount) -> None:
    session = session_for()
    with pytest.raises(ValueError):
        await AlertRepository(session).reserve_budget(
            7, TOKEN, amount_usd=amount, monthly_limit_usd="5", now=NOW
        )
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "overrides", [{"lease_token": "another-worker"}, {"lease_expires_at": NOW}]
)
async def test_stale_decision_cannot_settle_or_queue(overrides) -> None:
    session = session_for(result(decision(**overrides)))
    with pytest.raises(StaleClaimError):
        await AlertRepository(session).complete_decision(
            7,
            TOKEN,
            result={},
            delivery_choice="immediate_alert",
            actual_cost_usd=0,
            now=NOW,
        )
    assert session.execute.await_count == 1
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_daily_or_ignore_decision_cannot_queue_immediate_delivery() -> None:
    session = session_for()
    with pytest.raises(ValueError, match="Only immediate"):
        await AlertRepository(session).complete_decision(
            7,
            TOKEN,
            result={},
            delivery_choice="daily_report",
            actual_cost_usd=0,
            now=NOW,
            delivery=DeliveryRequest(123, "shock", "text", NOW + timedelta(hours=1)),
        )
    session.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_chunk_checkpoints_preserve_order_and_stop_conflicting_replays() -> None:
    item = delivery()
    session = session_for(*(result(item) for _ in range(7)))
    repository = AlertRepository(session)
    await repository.checkpoint_chunk(9, TOKEN, 0, 101, now=NOW)
    await repository.checkpoint_chunk(9, TOKEN, 0, 101, now=NOW)
    assert item.chunks_sent == 1
    assert item.message_ids == [101]
    with pytest.raises(ValueError, match="conflicts"):
        await repository.checkpoint_chunk(9, TOKEN, 0, 999, now=NOW)
    with pytest.raises(ValueError, match="in order"):
        await repository.checkpoint_chunk(9, TOKEN, 2, 103, now=NOW)
    with pytest.raises(ValueError, match="every chunk"):
        await repository.finish_delivery(9, TOKEN, status="delivered", now=NOW)
    await repository.checkpoint_chunk(9, TOKEN, 1, 102, now=NOW)
    await repository.finish_delivery(9, TOKEN, status="delivered", now=NOW)
    assert item.message_ids == [101, 102]
    assert item.status == "delivered"
    assert item.delivered_at == NOW


@pytest.mark.asyncio
async def test_known_old_event_revision_does_not_roll_back_latest_material_facts() -> None:
    event = MarketAlertEvent(
        id=2,
        event_key="issuer:event",
        revision=2,
        revision_key="corrected",
        revision_history=["original", "corrected"],
        payload={"fact": "corrected"},
        tickers=["ABC"],
        aliases=[],
        evidence=[{"url": "https://example.test/correction"}],
    )
    session = session_for(result(), result(event))

    saved = await AlertRepository(session).register_event(
        "issuer:event",
        scope="ABC",
        event_type="guidance",
        tickers=["ABC"],
        evidence=[{"url": "https://example.test/original"}],
        payload={"fact": "old"},
        revision_key="original",
        now=NOW,
        aliases=["other-provider-id"],
    )

    assert saved.revision == 2
    assert saved.revision_key == "corrected"
    assert saved.payload == {"fact": "corrected"}
    assert saved.aliases == ["other-provider-id"]
    assert len(saved.evidence) == 2


def test_alert_schema_keeps_retained_evidence_independent_and_deduplicates_delivery() -> None:
    for model in ALERT_MODELS:
        ddl = str(CreateTable(model.__table__).compile(dialect=postgresql.dialect()))
        assert "runtime_runs" not in ddl
        assert "REFERENCES articles" not in ddl
    delivery_keys = {
        tuple(column.name for column in constraint.columns)
        for constraint in MarketAlertDelivery.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("decision_id", "revision", "kind", "destination") in delivery_keys
    assert ("event_id", "revision", "kind", "destination") in delivery_keys


@pytest.mark.asyncio
async def test_invalid_delivery_does_not_settle_or_complete_decision() -> None:
    session = session_for()
    with pytest.raises(ValueError, match="expired"):
        await AlertRepository(session).complete_decision(
            7,
            TOKEN,
            result={},
            delivery_choice="immediate_alert",
            actual_cost_usd=0,
            now=NOW,
            delivery=DeliveryRequest(123, "news", "message", NOW),
        )
    session.execute.assert_not_awaited()
    session.flush.assert_not_awaited()


@pytest.mark.parametrize("kind", ["decision", "delivery"])
async def test_missing_claim_cannot_change_alert_state(kind):
    session = session_for(result())
    repository = AlertRepository(session)
    with pytest.raises(StaleClaimError):
        if kind == "decision":
            await repository.reserve_budget(
                7, TOKEN, amount_usd="0.01", monthly_limit_usd="1", now=NOW
            )
        else:
            await repository.finish_delivery(9, TOKEN, status="failed", now=NOW)
    assert session.execute.await_count == 1
    assert "FOR UPDATE" in sql(session.execute.call_args.args[0])
    session.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_metadata_revision_preserves_age_but_correction_or_trust_change_invalidates():
    from news_agent.alerts.evidence import ArticleEvidence
    from news_agent.storage.models import Article, Source

    source = Source(
        id=1, name="Issuer", url="https://issuer.example/feed", provider="rss",
        enabled=True, owner_user_id=None, trust_score=0.95, config={"primary_source": True},
    )
    article = Article(
        id=2, source_id=1, source_verified=True, revision=2,
        url="https://issuer.example/story?tracking=value", title="Guidance cut",
        extracted_text="Revenue forecast cut by 20 percent", content_hash="original",
        category="markets", published_at=NOW, provider_metadata={},
    )
    original = ArticleEvidence(
        article_id="2", revision=1, url=article.url, title=article.title,
        text=article.extracted_text, content_hash=article.content_hash, category=article.category,
        published_at=NOW - timedelta(minutes=30), first_seen_at=NOW - timedelta(minutes=29),
        source_name=source.name, provider=source.provider, trust_score=source.trust_score,
        primary_source=True,
    )
    session = session_for()
    session.execute = AsyncMock(return_value=Mock(all=Mock(return_value=[(article, source)])))
    repo = AlertRepository(session)
    checked = (await repo.current_evidence([original]))[0]
    assert checked.revision == 2
    assert checked.published_at == original.published_at
    assert checked.first_seen_at == original.first_seen_at
    article.published_at = NOW - timedelta(hours=3)
    assert (await repo.current_evidence([original]))[0].published_at == article.published_at
    article.extracted_text = "Correction: forecast cut by 80 percent"
    assert await repo.current_evidence([original]) == []
    article.extracted_text = original.text
    article.revision = original.revision
    source.trust_score = 0.5
    assert await repo.current_evidence([original]) == []
