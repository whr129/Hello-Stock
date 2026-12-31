from datetime import UTC, datetime, timedelta

from news_agent.alerts.decision import JevDecision, JevUsage
from news_agent.alerts.evidence import (
    ArticleEvidence,
    event_identity,
    latest_evidence,
    provider_observations,
)
from news_agent.alerts.policy import DeliveryPolicyConfig, format_alert, guard_delivery
from news_agent.alerts.service import build_evidence_state

NOW = datetime(2026, 10, 30, 16, tzinfo=UTC)


def article(**changes):
    data = dict(
        article_id="1",
        url="https://www.example.com/story?utm_source=x",
        title="Acme cuts annual profit guidance after factory closure",
        text="Evidence",
        published_at=NOW - timedelta(minutes=5),
        first_seen_at=NOW,
        tickers=["ACME"],
        trust_score=0.95,
        primary_source=True,
    )
    return ArticleEvidence(**(data | changes))


def decision(**changes):
    return JevDecision(
        **(
            dict(
                delivery="immediate_alert",
                confidence=0.96,
                materiality=2.0,
                event_type="guidance",
                reason_code="material_new_event",
                sentiments={},
                model="typesafe/jev-1.14",
                usage=JevUsage(input_tokens=0, output_tokens=0),
                probabilities={},
                attempts=1,
            )
            | changes
        )
    )


def config(**changes):
    return DeliveryPolicyConfig(**(dict(enabled=True, shadow_mode=False, chat_id=123) | changes))


def test_freshness_and_independent_corroboration():
    assert guard_delivery(decision(), [article()], config=config(), now=NOW).allowed
    stale = article(published_at=NOW - timedelta(hours=1))
    assert guard_delivery(decision(), [stale], config=config(), now=NOW).reason == "stale_evidence"
    secondary = article(primary_source=False)
    duplicate = article(article_id="2", primary_source=False)
    assert (
        guard_delivery(decision(), [secondary, duplicate], config=config(), now=NOW).reason
        == "insufficient_corroboration"
    )
    independent = article(
        article_id="3",
        url="https://independent.com/story",
        text="An independent account of the factory closure.",
        primary_source=False,
    )
    assert guard_delivery(decision(), [secondary, independent], config=config(), now=NOW).allowed


def test_cross_host_copies_have_one_vote_and_one_attributed_citation():
    first = article(primary_source=False, content_hash="wire-url", source_id="vendor")
    assert first.source_id == "example.com" and first.url == "https://www.example.com/story"
    mirror = article(
        article_id="2",
        url="https://mirror.example/story",
        title=first.title.upper(),
        text=" EVIDENCE  ",
        content_hash="mirror-url",
        primary_source=False,
    )
    rows = [mirror, first]
    assert event_identity(first).revision_key == event_identity(mirror).revision_key
    assert build_evidence_state(rows) == build_evidence_state([first])
    assert guard_delivery(decision(), rows, config=config(), now=NOW).reason == (
        "insufficient_corroboration"
    )
    assert mirror.url not in format_alert(decision(), rows)
    primary = article(
        article_id="3", url="https://issuer.example/release", trust_score=0.9,
        source_name="Issuer IR",
    )
    rows.insert(0, primary)
    assert latest_evidence(rows) == [primary]
    assert guard_delivery(decision(), rows, config=config(), now=NOW).allowed
    assert build_evidence_state(rows) == build_evidence_state([primary])
    formatted = format_alert(decision(), [*rows, primary])
    assert formatted.count(primary.url) == 1
    assert primary.title in formatted
    assert "Material new event" in formatted
    assert first.url not in formatted
    assert len(rows) == 3


def test_financial_rewrites_keep_order_provenance_and_corrections():
    original = article(
        title="Acme cuts annual guidance",
        text="Acme cuts revenue guidance to $8 billion and profit to $2 billion.",
        provider_metadata={"fiscal_period": "2026"},
    )
    rewrite = article(
        article_id="2", url="https://example.com/second",
        title="Acme lowers annual outlook",
        text="Acme reduces revenue forecast to $8 billion and profit to $2 billion.",
        provider_metadata={"fiscal_period": "2026"}, first_seen_at=NOW + timedelta(minutes=1),
    )
    assert latest_evidence([rewrite, original]) == [original]
    assert build_evidence_state([original, rewrite]) == build_evidence_state([original])
    for change in (
        {"text": "Acme reduces revenue forecast to $2 billion and profit to $8 billion."},
        {"text": rewrite.text + " The CEO resigned."},
        {"text": rewrite.text.replace("$8", "-$8")},
        {"text": rewrite.text.replace("reduces", "does not reduce")},
        {"text": rewrite.text.replace("billion", "million")},
        {"title": "Correction " + rewrite.title},
        {"provider_metadata": {"fiscal_period": "2027"}},
        {"provider_metadata": {"fiscal_period": "2026", "release_id": "other"}},
        {"revision": 2},
        {"tickers": []}, {"tickers": ["OTHER"]}, {"tickers": ["ACME", "OTHER"]},
        {"published_at": original.published_at + timedelta(hours=37)},
        {"url": "https://independent.example/report"},
    ):
        changed = ArticleEvidence.model_validate(rewrite.model_dump() | change)
        assert len(latest_evidence([original, changed])) == 2, change


def test_quiet_hours_cross_midnight_and_dst_fall_back():
    now = datetime(2026, 11, 1, 5, 45, tzinfo=UTC)  # First 01:45 in Toronto.
    evidence = article(published_at=now, first_seen_at=now)
    result = guard_delivery(
        decision(), [evidence], config=config(quiet_start="22:00", quiet_end="02:00"), now=now
    )
    assert result.reason == "quiet_hours"
    assert result.not_before == datetime(2026, 11, 1, 7, tzinfo=UTC)


def test_material_revision_bypasses_only_cooldown_after_jev_confirmation():
    from news_agent.alerts.policy import is_material_update

    history = [{"revision": 1, "status": "delivered"}]
    update = is_material_update(decision(), event_revision=2, delivery_history=history)
    assert update
    assert not is_material_update(decision(), event_revision=1, delivery_history=history)
    assert not is_material_update(
        decision(delivery="ignore"), event_revision=2, delivery_history=history
    )
    assert not is_material_update(
        decision(reason_code="routine_update"), event_revision=2, delivery_history=history
    )
    assert not is_material_update(
        decision(),
        event_revision=2,
        delivery_history=history + [{"revision": 2, "status": "unknown"}],
    )
    result = guard_delivery(
        decision(),
        [article()],
        config=config(),
        now=NOW,
        last_delivered_at=NOW - timedelta(minutes=1),
        material_update=update,
    )
    assert result.allowed
    capped = guard_delivery(
        decision(),
        [article()],
        config=config(max_per_hour=1),
        now=NOW,
        last_delivered_at=NOW - timedelta(minutes=1),
        recent_deliveries=[NOW - timedelta(minutes=1)],
        material_update=update,
    )
    assert not capped.allowed and capped.reason == "hourly_cap"
    stale = guard_delivery(
        decision(),
        [article(published_at=NOW - timedelta(hours=1))],
        config=config(),
        now=NOW,
        material_update=update,
    )
    assert not stale.allowed and stale.reason == "stale_evidence"


def test_vendor_observations_reject_unknown_tickers_and_bad_scores():
    rows = [
        {"ticker": "ACME", "ticker_sentiment_score": "0.4", "ticker_sentiment_label": "Bullish"},
        {"ticker": "BAD", "ticker_sentiment_score": "0.4", "ticker_sentiment_label": "Bullish"},
        {"ticker": "ACME", "ticker_sentiment_score": "nan", "ticker_sentiment_label": "Bullish"},
    ]
    observations = provider_observations(
        article(provider="alpha_vantage", provider_metadata={"ticker_sentiment": rows})
    )
    assert len(observations) == 1
    assert observations[0].label == "positive"
    assert observations[0].source_id == "example.com"
    (correction,) = provider_observations(
        article(
            revision=2,
            provider="polygon",
            provider_metadata={"insights": [{"ticker": "ACME", "sentiment": "negative"}]},
        )
    )
    assert correction.label == "negative"
    assert correction.revision == 2
