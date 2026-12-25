from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.research.analysis import explain_candidates, visible_candidate_explanations
from news_agent.research.scoring import SignalScorer
from news_agent.settings import Settings
from news_agent.storage.models import (
    Article,
    MarketMention,
    MarketSignalSnapshot,
    MarketSnapshot,
    Source,
)
from news_agent.storage.repositories import (
    MarketMentionRepository,
    MentionAggregate,
    _mention_evidence_payload,
    _select_preferred_signal_snapshots,
)


@pytest.mark.parametrize("reverse", [False, True])
async def test_exact_copies_count_once_before_signal_scoring_and_keep_issuer_citation(reverse):
    now = datetime.now(UTC)
    rows = []
    for index in range(1, 8):
        issuer = index == 1
        url = f"https://source{index}.example"
        source = Source(
            id=index, name=f"Publisher {index}", provider="rss" if issuer else "polygon",
            category="company_ir" if issuer else "news", enabled=True,
            url=url + "/feed", trust_score=0.9 if issuer else 0.94,
        )
        article = Article(
            id=index, title="Factory closure", source_id=index, source_verified=True,
            url=url + "/story", extracted_text="Production will fall by 10%.",
        )
        mention = MarketMention(
            id=index, ticker="ACME", source_id=index, article_id=index, source_family="news",
            evidence_text="Production will fall", mention_count=2, trust_score=source.trust_score,
            created_at=now + timedelta(seconds=index),
        )
        rows.append((mention, article, source))
    result = Mock()
    result.all.return_value = rows[::-1] if reverse else rows
    repo = MarketMentionRepository(AsyncMock(execute=AsyncMock(return_value=result)))
    (single,) = await repo.aggregate(since=now)
    assert (single.mention_count, single.source_count, single.average_trust) == (2, 1, 0.9)
    assert [item["source_name"] for item in single.evidence] == ["Publisher 1"]
    assert single.evidence[0]["article_url"] == rows[0][1].url
    snapshot = MarketSignalSnapshot(ticker="ACME", total_score=70, evidence=single.evidence)
    assert explain_candidates([snapshot])[0].evidence_strength == "developing"
    other = MarketMention(id=8, ticker="GOOD", mention_count=3, created_at=now)
    result.all.return_value = [*rows, (other, None, None)]
    assert await repo.top_tickers(since=now, limit=1) == ["GOOD"]
    result.all.return_value = rows[::-1] if reverse else rows
    # Identical excerpts are not proof of copying when the full documents differ.
    rows[1][1].extracted_text = "Production will fall by 20%."
    (changed,) = await repo.aggregate(since=now)
    assert (changed.mention_count, changed.source_count) == (4, 2)
    assert {item["source_name"] for item in changed.evidence} == {"Publisher 1", "Publisher 2"}
    snapshot.evidence = changed.evidence
    assert explain_candidates([snapshot])[0].evidence_strength == "strong"


def test_weighted_total_sorts_stronger_mentions_higher() -> None:
    scorer = SignalScorer(Settings(openai_api_key=""))
    now = datetime(2026, 5, 16, 12, 0, tzinfo=UTC)
    weak = MentionAggregate("MU", "memory chips", 1, 1, 0.5, now, [])
    strong = MentionAggregate("NVDA", "AI infrastructure", 6, 3, 0.8, now, [])

    weak_score = scorer.score(weak, window="24h", now=now)
    strong_score = scorer.score(strong, window="24h", now=now)

    assert strong_score.total_score > weak_score.total_score


def test_price_and_volume_components_use_snapshot_indicators() -> None:
    scorer = SignalScorer(Settings(openai_api_key=""))
    aggregate = MentionAggregate("MU", None, 2, 1, 0.5, datetime.now(UTC), [])
    snapshot = MarketSnapshot(
        symbol="MU",
        price=100,
        percent_change=4,
        indicators={"relative_volume": 3},
    )

    baseline = scorer.score(aggregate, window="24h").components
    observed = scorer.score(aggregate, window="24h", market_snapshot=snapshot).components

    assert observed.price_momentum > baseline.price_momentum == 50
    assert observed.volume_signal > baseline.volume_signal == 50


def test_score_includes_evidence_quality_and_novelty() -> None:
    scorer = SignalScorer(Settings(openai_api_key=""))
    aggregate = MentionAggregate(
        "NVDA",
        "AI infrastructure",
        4,
        2,
        0.9,
        datetime.now(UTC),
        [
            {
                "article_url": "https://example.com/nvda",
                "source_name": "Nvidia",
                "trust_score": 0.98,
                "source_health_score": 90,
                "evidence_cluster_id": "company:nvda",
            },
            {
                "article_url": "https://example.com/capex",
                "source_name": "Cloud Buyer",
                "trust_score": 0.9,
                "source_health_score": 80,
                "evidence_cluster_id": "filing:capex",
            },
        ],
    )

    score = scorer.score(aggregate, window="24h", theme_memory_count=0)

    assert score.components.evidence_quality > 70
    assert score.components.novelty > 80


def test_candidate_explanation_flags_missing_links_and_stale_single_source() -> None:
    snapshot = MarketSignalSnapshot(
        ticker="MU",
        theme="memory chips",
        window="24h",
        total_score=60,
        component_scores={"mention_velocity": 70},
        evidence=[{"text": "HBM demand coverage accelerated.", "source_family": "news"}],
        created_at=datetime.now(UTC) - timedelta(days=3),
    )

    explanation = explain_candidates([snapshot])[0]

    assert "source links are unavailable" in explanation.weak_evidence
    assert "only one distinct source is currently available" in explanation.weak_evidence
    assert "signal snapshot is stale" in explanation.weak_evidence
    assert explanation.evidence_strength == "weak"
    assert "not enough distinct sources for a strong candidate" in explanation.suppression_reasons


def test_visible_candidates_keep_only_the_first_strong_signal_per_ticker_and_theme() -> None:
    strong = MarketSignalSnapshot(
        ticker="NVDA",
        theme="AI infrastructure",
        window="24h",
        total_score=80,
        evidence=[
            {
                "article_url": "https://example.com/nvda",
                "source_name": "Nvidia",
                "source_family": "company",
                "trust_score": 0.98,
            }
        ],
        created_at=datetime.now(UTC),
    )
    developing = MarketSignalSnapshot(
        ticker="MU",
        theme="memory chips",
        window="24h",
        total_score=70,
        evidence=[
            {
                "article_url": "https://example.com/hbm",
                "source_name": "Example Markets",
                "trust_score": 0.8,
            }
        ],
        created_at=datetime.now(UTC),
    )

    early, current = explain_candidates([developing, strong])
    duplicate = replace(current, total_score=70)

    visible = visible_candidate_explanations([early, current, duplicate], limit=3)

    assert visible == [replace(current, rank=1)]
    assert visible[0].evidence_strength == "strong"


def test_only_independent_linked_sources_make_a_candidate_strong() -> None:
    first = {"article_url": "https://example.com/a", "source_name": "A", "trust_score": 0.8}
    second = {"article_url": "https://example.com/b", "source_name": "B", "trust_score": 0.9}
    snapshot = MarketSignalSnapshot(ticker="NVDA", total_score=82, evidence=[first, second])
    (independent,) = explain_candidates([snapshot])
    assert independent.evidence_strength == "strong"
    assert independent.distinct_source_count == independent.linked_source_count == 2
    assert independent.max_trust_score == 0.9

    snapshot.evidence = [
        dict(item, evidence_cluster_id="same-wire-story") for item in (first, second)
    ]
    (syndicated,) = explain_candidates([snapshot])
    assert syndicated.evidence_strength == "developing"


def test_mention_evidence_payload_includes_article_and_source_links() -> None:
    published_at = datetime(2026, 5, 23, 12, 0, tzinfo=UTC)
    mention = MarketMention(
        id=7,
        ticker="MU",
        theme="memory chips",
        article_id=3,
        source_id=2,
        evidence_text="HBM demand coverage accelerated.",
        source_family="news",
        trust_score=0.8,
        created_at=published_at,
    )
    article = Article(
        id=3,
        source_id=2,
        url="https://example.com/hbm",
        title="HBM demand accelerates",
        content_hash="abc",
        published_at=published_at,
    )
    source = Source(
        id=2,
        name="Example Markets",
        url="https://example.com/feed.xml",
        provider="rss",
        external_account="https://example.com/feed.xml",
    )

    payload = _mention_evidence_payload(mention, article, source)

    assert payload["article_title"] == "HBM demand accelerates"
    assert payload["article_url"] == "https://example.com/hbm"
    assert payload["source_name"] == "Example Markets"
    assert payload["source_provider"] == "rss"
    assert payload["evidence_text"] == "HBM demand coverage accelerated."


def test_preferred_signal_snapshots_choose_linked_latest_distinct_signals() -> None:
    older_unlinked = MarketSignalSnapshot(
        ticker="MU",
        theme="memory chips",
        window="24h",
        total_score=90,
        evidence=[{"article_id": 1, "text": "old"}],
        created_at=datetime(2026, 5, 20, tzinfo=UTC),
    )
    newer_linked = MarketSignalSnapshot(
        ticker="MU",
        theme="memory chips",
        window="24h",
        total_score=40,
        evidence=[{"article_url": "https://example.com/hbm", "text": "new"}],
        created_at=datetime(2026, 5, 23, tzinfo=UTC),
    )
    other_signal = MarketSignalSnapshot(
        ticker="NVDA",
        theme="AI infrastructure",
        window="24h",
        total_score=50,
        evidence=[{"article_url": "https://example.com/ai", "text": "ai"}],
        created_at=datetime(2026, 5, 22, tzinfo=UTC),
    )

    selected = _select_preferred_signal_snapshots(
        [older_unlinked, newer_linked, other_signal],
        limit=5,
    )

    assert selected == [newer_linked, other_signal]
