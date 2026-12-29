from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

from news_agent.research import agents
from news_agent.research.reporting import (
    GUARDRAIL_TEXT,
    format_candidates,
    format_signal,
    format_source_health,
)
from news_agent.research.schemas import (
    CandidateExplanation,
    CompanyResearchPacket,
    ResearchClaim,
    ResearchFinancialFact,
    ResearchWebEvidence,
)
from news_agent.settings import Settings
from news_agent.storage.models import Source


def test_candidate_report_includes_components_evidence_and_guardrail() -> None:
    text = format_candidates(
        [
            CandidateExplanation(
                ticker="MU",
                theme="memory chips",
                rank=1,
                total_score=78,
                components={"mention_velocity": 80, "source_diversity": 40},
                evidence=[{"text": "HBM demand coverage accelerated.", "source_family": "news"}],
                weak_evidence=["filings catalyst not confirmed"],
            )
        ]
    )

    assert "MU - memory chips - score 78 - weak evidence" in text
    assert "Why this ranked:" in text
    assert "Score drivers:" in text
    assert "Source quality:" in text
    assert "HBM demand coverage accelerated." in text
    assert "Stored evidence, link unavailable" in text
    assert GUARDRAIL_TEXT in text


def test_candidate_report_shows_validated_sources_up_to_configured_limit() -> None:
    text = format_candidates(
        [
            CandidateExplanation(
                ticker="MU",
                theme="memory chips",
                rank=1,
                total_score=78,
                components={"mention_velocity": 80, "source_diversity": 60},
                evidence=[
                    {
                        "article_title": "HBM demand accelerates",
                        "article_url": "https://example.com/hbm",
                        "article_url_status": "available",
                        "source_name": "Example Markets",
                        "published_at": "2026-05-23T12:00:00+00:00",
                        "evidence_text": "HBM demand coverage accelerated.",
                        "trust_score": 0.8,
                    },
                    {
                        "article_title": "Second source",
                        "article_url": "https://example.com/2",
                        "article_url_status": "available",
                    },
                ],
                weak_evidence=[],
                evidence_strength="strong",
                distinct_source_count=2,
                linked_source_count=2,
                max_trust_score=0.8,
            )
        ],
        max_evidence_items=1,
    )

    assert "HBM demand accelerates - Example Markets, 2026-05-23" in text
    assert "https://example.com/hbm" in text
    assert "Why it matters:" in text
    assert "HBM demand coverage accelerated." in text
    assert "Second source" not in text
    assert "https://example.com/2" not in text


def test_candidate_report_does_not_print_unchecked_or_failed_urls_as_links() -> None:
    text = format_candidates(
        [
            CandidateExplanation(
                ticker="MU",
                theme="memory chips",
                rank=1,
                total_score=78,
                components={"mention_velocity": 80},
                evidence=[
                    {
                        "article_title": "Unchecked HBM demand",
                        "article_url": "https://example.com/unchecked",
                        "source_name": "Example Markets",
                    },
                    {
                        "article_title": "Failed HBM demand",
                        "article_url": "https://example.com/failed",
                        "article_url_status": "unavailable",
                        "source_name": "Example Markets",
                    },
                ],
                weak_evidence=[],
            )
        ]
    )

    assert "https://example.com/unchecked" not in text
    assert "https://example.com/failed" not in text
    assert "link not checked yet" in text
    assert "link unavailable after validation" in text
    assert text.count("Why it matters:") == 2


def test_signal_report_shows_movement_and_warns_about_weak_evidence() -> None:
    current = CandidateExplanation(
        ticker="MU",
        theme=None,
        rank=2,
        total_score=60,
        components={"mention_velocity": 70},
        evidence=[],
        weak_evidence=["source diversity is limited"],
    )

    text = format_signal([current, replace(current, total_score=50)], "MU")

    assert "MU signal explanation" in text
    assert "Score movement: up 10 points" in text
    assert "Evidence chain: not enough stored evidence yet." in text
    assert "source diversity is limited" in text
    assert GUARDRAIL_TEXT in text


def test_candidate_report_adds_cited_live_research_without_changing_score() -> None:
    evidence = ResearchWebEvidence(
        id="sec",
        ticker="NVDA",
        title="Nvidia quarterly report",
        publisher="sec.gov",
        url="https://www.sec.gov/example",
        canonical_url="https://www.sec.gov/example",
        source_kind="filing",
        source_tier=1,
        trust_score=0.99,
        primary=True,
        published_at=datetime(2026, 5, 20, tzinfo=UTC),
        event_at=None,
        retrieved_at=datetime(2026, 5, 21, tzinfo=UTC),
        summary="Quarterly results.",
    )
    packet = CompanyResearchPacket(
        ticker="NVDA",
        company_name="Nvidia",
        identity_status="matched",
        as_of=datetime(2026, 5, 21, tzinfo=UTC),
        status="complete",
        overview="Nvidia designs accelerated-computing platforms.",
        overview_evidence_ids=["sec"],
        financial_period="FY2026 Q1",
        financial_facts=[
            ResearchFinancialFact(
                metric="Revenue",
                value="44.1",
                unit="billion",
                currency="USD",
                period_end="2026-04-26",
                comparison_basis="reported period",
                evidence_ids=["sec"],
            )
        ],
        risks=[ResearchClaim(text="Export controls remain a risk.", evidence_ids=["sec"])],
        evidence=[evidence],
        confidence=0.9,
    )
    candidate = CandidateExplanation(
        ticker="NVDA",
        theme="AI infrastructure",
        rank=1,
        total_score=88,
        components={},
        evidence=[],
        weak_evidence=[],
    )

    text = format_candidates([candidate], company_research={"NVDA": packet})

    assert "score 88" in text
    assert "does not change the stored score" in text
    assert "Revenue: 44.1 USD billion" in text
    assert "Export controls remain a risk. [sec]" in text
    assert "https://www.sec.gov/example" in text
    assert "Research priority:" in text


async def test_source_health_report_lists_status_and_score(monkeypatch) -> None:
    source = Source(
        name="Example Feed",
        provider="rss",
        url="https://example.com/feed.xml",
        external_account="https://example.com/feed.xml",
        enabled=True,
        config={"source_health": {"fetched": 10, "accepted": 8, "saved": 5}},
        last_fetched_at=datetime.now(UTC),
        last_success_at=datetime.now(UTC),
    )

    monkeypatch.setattr(agents.SourceRepository, "list_all", AsyncMock(return_value=[source]))
    agent = agents.ResearchSubagent(AsyncMock, Settings(openai_api_key=""))
    result = await agent.run({"command": "/sourcehealth", "message_text": "/sourcehealth"})

    assert result["metadata"]["plan"] == "source_health"
    text = result["response"]

    assert "Research source health" in text
    assert "Example Feed" in text
    assert "score" in text


def test_source_health_explains_cooldown_recovery_without_provider_error_text():
    retry = datetime.now(UTC) + timedelta(hours=1)

    def source(name, state):
        item = Source(
            name=name, enabled=True, config={}, last_error="https://secret.invalid/token"
        )
        item.poll_health = state
        return item

    paused = source("Paused feed", {
        "error": "http_403", "retry_at": retry.isoformat(), "review": True,
    })
    recovered = source("Recovered feed", {"events": [{"error": None}]})
    legacy = source("Legacy feed", None)
    disabled = source("Retired feed", None)
    disabled.enabled = False
    text = format_source_health([recovered, paused, legacy, disabled])
    assert "Retired feed" not in text and "Disabled sources" in text
    assert text.index("Paused feed") < text.index("Recovered feed")
    assert text.count("Collection interrupted") == 2
    assert "HTTP 403" in text
    assert "Next collection attempt at or after " + retry.isoformat() in text
    assert "Source review required" in text
    assert "Collection recovered" in text
    assert "secret" not in text


def test_source_health_distinguishes_unpolled_failed_empty_and_old_sources():
    now = datetime.now(UTC)
    sources = [
        Source(name="New", enabled=True, config={}),
        Source(
            name="Failed",
            enabled=True,
            config={},
            last_fetched_at=now,
            last_error="timeout",
            poll_health={"error": "timeout"},
        ),
        Source(
            name="Empty",
            enabled=True,
            config={},
            last_fetched_at=now,
            last_success_at=now,
        ),
        Source(
            name="Old",
            enabled=True,
            config={},
            last_fetched_at=now - timedelta(days=3),
            last_success_at=now - timedelta(days=3),
        ),
        Source(
            name="Fast",
            enabled=True,
            config={"alert_last_success_at": now.isoformat()},
        ),
    ]
    text = format_source_health(sources)
    lines = {line.split(":", 1)[0]: line for line in text.splitlines() if line.startswith("- ")}
    assert lines["- New"] == "- New: not yet checked"
    assert "failing" in lines["- Failed"]
    assert "healthy" in lines["- Empty"] and "0/0 fetched" in lines["- Empty"]
    assert "healthy" not in lines["- Old"] and "score" in lines["- Old"]
    assert "not yet checked" not in lines["- Fast"]


def test_source_health_uses_latest_success_across_fast_and_bulk_polls():
    now = datetime.now(UTC)
    old = now - timedelta(days=90)
    sources = [
        Source(name="Fresh fast", enabled=True, config={"alert_last_success_at": now.isoformat()}),
        Source(
            name="Stale fast",
            enabled=True,
            config={
                "alert_last_success_at": old.isoformat(),
                "alert_last_fetched_at": now.isoformat(),
            },
        ),
        Source(
            name="Fast recovered",
            enabled=True,
            last_success_at=old,
            config={"alert_last_success_at": now.isoformat()},
        ),
        Source(
            name="Bulk recovered",
            enabled=True,
            last_success_at=now,
            config={"alert_last_success_at": old.isoformat()},
        ),
        Source(
            name="Failed fast",
            enabled=True,
            config={"alert_last_fetched_at": now.isoformat()},
            poll_health={"error": "timeout"},
        ),
    ]
    text = format_source_health(sources)
    lines = {line.split(":", 1)[0]: line for line in text.splitlines() if line.startswith("- ")}
    assert "healthy" in lines["- Fresh fast"]
    assert "stale" in lines["- Stale fast"]
    assert "healthy" in lines["- Fast recovered"]
    assert "healthy" in lines["- Bulk recovered"]
    assert "failing" in lines["- Failed fast"]
    assert "healthy" not in lines["- Failed fast"]
    assert text.index("Failed fast") < text.index("Stale fast") < text.index("Fresh fast")
