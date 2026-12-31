from datetime import UTC, datetime, timedelta

from news_agent.alerts.sentiment import (
    SentimentObservation,
    aggregate_windows,
    evaluate_change,
)

NOW = datetime(2026, 10, 30, 18, tzinfo=UTC)


def observation(article, label="negative", *, hours=1, **kwargs):
    published = NOW - timedelta(hours=hours)
    return SentimentObservation(
        **{
            "article_id": article,
            "ticker": "NVDA",
            "provider": "jev",
            "model_version": "1.14",
            "label": label,
            "source_id": article,
            "published_at": published,
            "first_seen_at": published + timedelta(minutes=5),
            **kwargs,
        }
    )


def windows(items, **kwargs):
    return aggregate_windows(
        items,
        **{
            "ticker": "NVDA",
            "provider": "jev",
            "model_version": "1.14",
            "as_of": NOW,
            **kwargs,
        },
    )


def covered_change():
    return [
        *(observation(f"old-{i}", "positive", hours=30 + i) for i in range(3)),
        *(observation(f"new-{i}", "negative", hours=1 + i / 10) for i in range(3)),
    ]


def test_conflicting_same_revision_is_unknown_regardless_of_arrival_order():
    positive = observation("a", "positive")
    negative = observation("a", "negative")
    first = windows([positive, negative, positive])
    second = windows([negative, positive, negative])
    assert first == second
    assert first.current.story_count == 0
    assert first.latest_eligible_at is None


def test_change_requires_distinct_new_batches_and_does_not_fire_on_repeat_polling():
    items = covered_change()
    first = evaluate_change(windows(items))
    assert not first.eligible
    assert first.reason == "awaiting_confirmation"
    assert first.delta == -2
    repeated = evaluate_change(windows(items), previous=first.state)
    assert not repeated.eligible
    assert repeated.reason == "no_new_batch"
    assert repeated.state.consecutive_batches == 1
    second = evaluate_change(
        windows(
            [
                *items,
                observation("fresh", hours=0.2, first_seen_at=NOW - timedelta(minutes=5)),
            ]
        ),
        previous=repeated.state,
    )
    assert second.eligible
    assert second.reason == "sustained_change"
    assert second.state.last_alert_at is None


def test_late_and_revised_evidence_does_not_confirm_a_change():
    items = covered_change()
    first = evaluate_change(windows(items))
    late = observation("late", hours=5, first_seen_at=NOW - timedelta(minutes=1))
    result = evaluate_change(windows([*items, late]), previous=first.state)
    assert not result.eligible
    assert result.reason == "no_new_batch"
    assert result.state.consecutive_batches == 1


def test_low_coverage_outage_or_model_change_resets_confirmation():
    initial = evaluate_change(windows(covered_change()))
    outage = evaluate_change(
        windows(covered_change()), previous=initial.state, provider_healthy=False
    )
    assert outage.reason == "provider_unavailable"
    assert outage.state.consecutive_batches == 0
    low = evaluate_change(windows([observation("one")]), previous=initial.state)
    assert low.reason == "insufficient_coverage"
    assert low.state.consecutive_batches == 0
    changed = [item.model_copy(update={"model_version": "1.15"}) for item in covered_change()]
    new_model = evaluate_change(windows(changed, model_version="1.15"), previous=initial.state)
    assert not new_model.eligible
    assert new_model.state.consecutive_batches == 1
