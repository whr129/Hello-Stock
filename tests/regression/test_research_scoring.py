from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

from news_agent.research.analysis import explain_candidates
from news_agent.research.scoring import SignalScorer
from news_agent.settings import Settings
from news_agent.storage.models import (
    Article,
    MarketMention,
    MarketSignalSnapshot,
    Source,
)
from news_agent.storage.repositories import (
    MarketMentionRepository,
    MentionAggregate,
    _select_preferred_signal_snapshots,
)


async def test_exact_copies_count_once_before_signal_scoring_and_keep_issuer_citation():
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
    result.all.return_value = rows[::-1]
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
    result.all.return_value = rows
    # Identical excerpts are not proof of copying when the full documents differ.
    rows[1][1].extracted_text = "Production will fall by 20%."
    (changed,) = await repo.aggregate(since=now)
    assert (changed.mention_count, changed.source_count) == (4, 2)
    assert {item["source_name"] for item in changed.evidence} == {"Publisher 1", "Publisher 2"}
    snapshot.evidence = changed.evidence
    assert explain_candidates([snapshot])[0].evidence_strength == "strong"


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
