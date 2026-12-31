from datetime import UTC, datetime, timedelta

from news_agent.research.source_health import (
    source_is_suppressed,
    update_source_health_metrics,
)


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
