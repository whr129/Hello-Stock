from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.alerts.decision import JevDecision, JevError, JevUsage
from news_agent.alerts.evidence import ArticleEvidence
from news_agent.alerts.service import MarketAlertService
from news_agent.settings import Settings

NOW = datetime(2026, 10, 30, 16, tzinfo=UTC)


def evidence(**updates):
    return ArticleEvidence(
        **(
            dict(
                article_id="1",
                url="https://example.com/story",
                title="Acme updates guidance",
                text="Confirmed source evidence",
                tickers=["ACME"],
                published_at=NOW - timedelta(minutes=1),
                first_seen_at=NOW,
                trust_score=0.95,
                primary_source=True,
            )
            | updates
        )
    )


def judgment(delivery="immediate_alert"):
    return JevDecision(
        delivery=delivery,
        confidence=0.98,
        materiality=2.0,
        event_type="guidance",
        reason_code="material_new_event",
        sentiments={"ACME": "negative"},
        model="typesafe/jev-1.14",
        usage=JevUsage(input_tokens=100, output_tokens=0, cost=0.00001),
        probabilities={},
        attempts=1,
    )


class Result:
    def __init__(self, values=()):
        self.values = values

    def all(self):
        return list(self.values)


class Session:
    def __init__(self, tracker):
        self.tracker = tracker

    async def __aenter__(self):
        self.tracker["active"] += 1
        return self

    async def __aexit__(self, *args):
        self.tracker["active"] -= 1

    async def commit(self):
        self.tracker["commits"] += 1

    async def execute(self, *args, **kwargs):
        return Result()

    async def scalars(self, *args, **kwargs):
        return Result()


class Repository:
    def __init__(self, session):
        self.tracker = session.tracker

    async def current_evidence(self, records, **kwargs):
        return records

    async def supersede_unsent(self, **kwargs):
        return True, None

    async def claim_decision(self, decision_id, **kwargs):
        if self.tracker.get("claimed"):
            return None
        self.tracker["claimed"] = True
        return SimpleNamespace(
            lease_token="lease",
            input_payload=self.tracker["payload"],
            kind="shock",
            event_id=1,
            event_revision=1,
        )

    async def reserve_budget(self, *args, **kwargs):
        self.tracker["reserved"] = kwargs["amount_usd"]
        return self.tracker.get("budget", True)

    async def fail_decision(self, *args, **kwargs):
        self.tracker["failure"] = kwargs

    async def complete_decision(self, *args, **kwargs):
        self.tracker["completion"] = kwargs


@pytest.fixture
def setup():
    tracker = {"active": 0, "commits": 0}
    settings = Settings(
        _env_file=None,
        openrouter_api_key="test-key",
        market_alert_strict_sources=False,  # Synthetic ACME publisher.
        market_alerts_enabled=True,
        market_alert_shadow_mode=False,
        market_alert_chat_id=123,
    )
    client = SimpleNamespace(assess=AsyncMock(return_value=judgment()))
    service = MarketAlertService(
        lambda: Session(tracker),
        settings,
        client=client,
        started_at=NOW,
        repository_type=Repository,
    )
    tracker["payload"] = {"state": service._state([evidence()]), "tickers": ["ACME"]}
    return service, client, tracker


async def test_openai_uses_its_key_and_stores_billing_rejection_without_a_retry(setup):
    previous, client, tracker = setup
    settings = previous.settings.model_copy(
        update={"market_alert_decision_provider": "openai", "openai_api_key": "openai-test-key"}
    )
    service = MarketAlertService(
        previous.factory, settings, client=client, repository_type=Repository
    )
    assert service.revision.startswith("openai:gpt-6-luna:")
    assert service.revision != previous.revision
    client.assess.side_effect = JevError(
        "billing_limit", status_code=429, usage=JevUsage(input_tokens=0, output_tokens=0, cost=0)
    )
    assert await service._process_decision(1, NOW) == "billing_blocked"
    assert service._billing_blocked_until >= NOW + timedelta(minutes=15)
    assert tracker["failure"]["retry_at"] is None
    assert tracker["failure"]["actual_cost_usd"] == 0
    assert not service._auth_blocked
    assert "completion" not in tracker


async def test_full_text_identity_survives_clipping_without_changing_paid_prompt(setup):
    service, client, tracker = setup
    state = service._state([evidence(text="X" * 20000)])
    item, = state["evidence"]
    assert len(item["text"]) == 500
    assert item["article_id"] == "1" and item["copy_key"]
    assert service._reservation({"state": state, "tickers": ["ACME"]}) >= 0.025
    tracker["payload"]["state"] = state
    assert await service._process_decision(1, NOW) == "queued"
    assert "copy_key" not in client.assess.call_args.args[0]["evidence"][0]


async def test_sentiment_requires_distinct_batches_and_queues_jev_review(setup):
    service, client, tracker = setup
    service.started_at = NOW - timedelta(hours=1)
    records = []
    for index in range(12):
        prior = index < 6
        published = NOW - timedelta(hours=25) if prior else NOW - timedelta(minutes=5)
        records.append(
            evidence(
                article_id=str(index),
                url=f"https://publisher{index % 2}.example/story{index}",
                title=f"ACME story number {index}",
                provider="polygon",
                published_at=published,
                first_seen_at=published,
                provider_metadata={
                    "insights": [
                        {"ticker": "ACME", "sentiment": "positive" if prior else "negative"}
                    ]
                },
            )
        )
    service._articles = AsyncMock(side_effect=lambda *args, **kwargs: records)
    snapshots = []
    reviews = []

    class SentimentRepository:
        def __init__(self, session):
            pass

        async def list_recent_events(self, **kwargs):
            return []

        async def list_recent_decisions(self, **kwargs):
            return []

        async def latest_sentiment(self, *args):
            return snapshots[-1] if snapshots else None

        async def save_sentiment(self, **kwargs):
            snapshots.append(SimpleNamespace(**kwargs))

        async def register_event(self, *args, **kwargs):
            return SimpleNamespace(id=4)

        async def prepare_decision(self, *args, **kwargs):
            reviews.append(kwargs)

    class HealthySession(Session):
        async def scalars(self, *args, **kwargs):
            return Result(
                [
                    SimpleNamespace(
                        provider="polygon", enabled=True, last_error=None, last_success_at=NOW
                    )
                ]
            )

    service.factory = lambda: HealthySession(tracker)
    service.repository_type = SentimentRepository
    await service._sentiments(NOW)
    assert snapshots[-1].gaps == ["awaiting_confirmation"]
    assert not reviews
    await service._sentiments(NOW + timedelta(seconds=30))
    assert not reviews  # Polling the same data is not a confirmation batch.
    records.append(
        evidence(
            article_id="12",
            url="https://mirror.example/repost",
            title=records[-1].title,
            provider="polygon",
            published_at=NOW + timedelta(seconds=32),
            first_seen_at=NOW + timedelta(seconds=32),
            provider_metadata=records[-1].provider_metadata,
        )
    )
    await service._sentiments(NOW + timedelta(seconds=40))
    assert not reviews and snapshots[-1].windows["current"]["source_count"] == 2
    assert snapshots[-1].watermark == snapshots[0].watermark
    records.append(
        evidence(
            article_id="13",
            url="https://publisher0.example/new",
            title="ACME newly reported independent development",
            provider="polygon",
            published_at=NOW + timedelta(seconds=45),
            first_seen_at=NOW + timedelta(seconds=45),
            provider_metadata={"insights": [{"ticker": "ACME", "sentiment": "negative"}]},
        )
    )
    await service._sentiments(NOW + timedelta(minutes=1))
    assert len(reviews) == 1
    assert reviews[0]["kind"] == "sentiment"
    assert reviews[0]["input_payload"]["state"]["sentiment_windows"]["current"]["mean"] == -1
    # Durable review still goes through the paid decision lifecycle.
    client.assess.assert_not_awaited()


def test_sentiment_health_uses_fast_collector_state_and_fails_closed(setup):
    service, _, _ = setup
    source = SimpleNamespace(
        enabled=True,
        last_success_at=None,
        last_error="old-refresh-error",
        config={"alert_last_success_at": NOW.isoformat(), "alert_last_error": None},
    )
    assert service._source_healthy(source, NOW)
    source.config["issuer_pending_pages"] = 1
    assert not service._source_healthy(source, NOW)
    source.config.pop("issuer_pending_pages")
    source.config["issuer_page_checks"] = {"page": (NOW - timedelta(hours=3)).isoformat()}
    assert not service._source_healthy(source, NOW)
    source.config.pop("issuer_page_checks")
    source.poll_health = {"error": "http_429"}
    assert not service._source_healthy(source, NOW)
    source.poll_health = None
    source.config["alert_last_error"] = "http_401"
    assert not service._source_healthy(source, NOW)
    source.config = {"alert_last_success_at": "invalid"}
    assert not service._source_healthy(source, NOW)
    source.config = {"alert_last_success_at": (NOW - timedelta(hours=3)).isoformat()}
    assert not service._source_healthy(source, NOW)


@pytest.mark.parametrize(
    ("reason", "expected", "stored_error"),
    [
        ("oversized", "input_too_large", "input_too_large"),
        ("disabled", "unavailable", "capability_unavailable"),
    ],
)
async def test_preflight_rejections_commit_without_reserving_or_calling_provider(
    setup, reason, expected, stored_error
):
    service, client, tracker = setup
    if reason == "oversized":
        tracker["payload"]["state"]["extra_context"] = "x" * 12001
    else:
        service.allowed = frozenset()
    assert await service._process_decision(1, NOW) == expected
    client.assess.assert_not_awaited()
    assert "reserved" not in tracker
    assert tracker["commits"] == 1
    assert tracker["failure"] == {
        "error": stored_error,
        "retry_at": None,
        "now": NOW,
        "status": "blocked",
        "actual_cost_usd": 0,
    }
