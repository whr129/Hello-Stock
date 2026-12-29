from datetime import UTC, datetime, timedelta

from news_agent.storage.models import Source
from news_agent.v2.health import feed_health, source_collection_health


def test_feed_health_counts_only_approved_public_sources_and_honest_times():
    now = datetime(2026, 12, 24, tzinfo=UTC)

    def source(**kwargs):
        values = {
            "url": "https://www.bls.gov/feed/cpi.rss",
            "provider": "rss",
            "enabled": True,
            "config": {"research_enabled": True, "research_review_kind": "bls_cpi"},
            "last_success_at": now,
            "owner_user_id": None,
        }
        return Source(**(values | kwargs))

    sources = [
        source(),
        source(owner_user_id=1),
        source(enabled=False),
        source(last_success_at=now + timedelta(seconds=1)),
        source(last_success_at=now - timedelta(hours=3), last_error="private detail"),
    ]
    result = feed_health(sources, now)
    assert result["bls_cpi"] == {"approved": 3, "fresh": 1, "errors": 1}
    assert result["bls_jobs"] == {"approved": 0, "fresh": 0, "errors": 0}
    assert set(result) == {"fed_policy", "bls_cpi", "bls_jobs"}
    assert "private" not in str(result)


def test_collection_health_distinguishes_recovery_cooldown_and_private_sources(monkeypatch):
    now = datetime(2026, 12, 25, tzinfo=UTC)
    monkeypatch.setattr(
        "news_agent.v2.health.approved_source", lambda s: "issuer_release" if s.id == 1 else None
    )

    def source(source_id, **values):
        item = Source(id=source_id, enabled=True, owner_user_id=None, config={}, **values)
        return item

    paused = source(1, last_success_at=now - timedelta(hours=3))
    paused.poll_health = {
        "error": "http_403", "review": True,
        "retry_at": (now + timedelta(hours=1)).isoformat(),
        "events": [{"at": now.isoformat(), "error": "http_403"}],
    }
    recovered = source(2, last_error="OLD_PRIVATE_ERROR")
    recovered.poll_health = {
        "events": [
            {"at": (now - timedelta(hours=1)).isoformat(), "error": "http_503"},
            {"at": now.isoformat(), "error": None},
            {"at": (now - timedelta(days=2)).isoformat(), "error": "http_503"},
        ]
    }
    legacy = source(3, last_error="PRIVATE_PROVIDER_URL")
    legacy.poll_health = None
    disabled = source(4)
    disabled.enabled = False
    disabled.poll_health = paused.poll_health
    private = source(5)
    private.owner_user_id = 3
    private.poll_health = paused.poll_health
    result = source_collection_health([paused, recovered, legacy, disabled, private], now)
    assert result == {
        "active_sources": 3, "current_errors": 2, "cooldown_sources": 1,
        "review_required": 1, "overdue_issuer_sources": 1,
        "retained_failure_events_24h": 2, "retained_recoveries_24h": 1,
        "pending_issuer_pages": 0,
    }
    assert "PRIVATE" not in str(result)


def test_collection_health_ignores_malformed_and_future_history():
    now = datetime(2026, 12, 25, tzinfo=UTC)
    source = Source(enabled=True, owner_user_id=None, config={})
    source.poll_health = {
        "error": "provider_failed", "retry_at": "invalid",
        "events": [
            {"at": "invalid", "error": "provider_failed"},
            {"at": "2026-12-25", "error": "provider_failed"},
            {"at": (now + timedelta(seconds=1)).isoformat(), "error": "provider_failed"},
        ],
    }
    result = source_collection_health([source], now)
    assert result["current_errors"] == 1
    assert result["cooldown_sources"] == result["retained_failure_events_24h"] == 0
