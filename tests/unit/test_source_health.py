from datetime import UTC, datetime, timedelta

from news_agent.research.source_health import (
    score_source_health,
    source_is_suppressed,
    update_source_health_metrics,
)


def test_source_health_scores_high_impact_successful_source() -> None:
    config = update_source_health_metrics(
        {},
        fetched=10,
        accepted=8,
        saved=5,
        link_checked=5,
        link_available=5,
    )

    health = score_source_health(
        config=config,
        last_success_at=datetime.now(UTC),
        last_fetched_at=datetime.now(UTC),
        last_error=None,
    )

    assert health.score > 70
    assert health.status == "healthy"


def test_stale_low_signal_source_is_suppressed_unless_overridden() -> None:
    config = update_source_health_metrics({}, fetched=20, rejected=20)
    stale = datetime.now(UTC) - timedelta(days=4)
    history = {
        "last_success_at": stale,
        "last_fetched_at": stale,
        "last_error": "empty feed",
        "minimum_score": 60,
    }

    assert source_is_suppressed(config=config, **history)
    config["source_health_override"] = True
    assert not source_is_suppressed(config=config, **history)
