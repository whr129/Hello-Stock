from datetime import UTC, datetime, timedelta

from news_agent.storage.models import Source
from news_agent.v2.health import feed_health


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
