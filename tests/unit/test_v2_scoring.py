"""Cost and research-ranking boundaries; no provider requests."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from news_agent.alerts.decision import JevDecision, JevUsage
from news_agent.alerts.openai_decision import OPENAI_DECISION_MODEL
from news_agent.storage.models import Source
from news_agent.v2.eligibility import FEEDS, approved_source, review_eligibility
from news_agent.v2.models import MarketObservation
from news_agent.v2.projection import aggregate_companies
from news_agent.v2.scoring import (
    ResearchScoringService,
    input_digest,
    observation_key,
    request_reservation,
    research_inputs,
    validated_materiality,
)

NOW = datetime(2026, 11, 1, tzinfo=UTC)


def eligible_pair(kind="sec_8k"):
    host, path = FEEDS[kind]
    suffix = "?action=getcurrent&type=8-K" if kind == "sec_8k" else ""
    source = Source(
        id=1,
        url=f"https://{host}{path}{suffix}",
        enabled=True,
        config={"research_enabled": True, "research_review_kind": kind},
    )
    paths = {
        "sec_8k": "/Archives/edgar/data/1/filing.htm",
        "sec_suspensions": "/files/litigation/suspensions/2026/order.pdf",
        "fed_policy": "/newsevents/pressreleases/monetary20261101a.htm",
        "bls_cpi": "/news.release/archives/cpi_11012026.htm",
        "bls_jobs": "/news.release/empsit.htm",
    }
    observation = MarketObservation(
        source_id=1,
        public=True,
        url=f"https://{host}{paths[kind]}",
        title="Federal Reserve issues FOMC statement",
        excerpt="Verified research facts.",
        published_at=NOW,
        observed_at=NOW,
        metadata_json={
            "filing_form": "8-K",
            "filing_items": ["2.02"],
            "accession_number": "0000000001-26-000001",
            "release_id": "release-1",
        },
    )
    return source, observation


def decision(**changes):
    fields = dict(
        delivery="immediate_alert",
        confidence=0.9,
        materiality=2.5,
        event_type="earnings",
        reason_code="material_new_event",
        sentiments={},
        model=OPENAI_DECISION_MODEL,
        provider="openai",
        attempts=1,
        usage=JevUsage(input_tokens=10, output_tokens=0, cost=0.001),
        probabilities={"materiality": {"0": 0.0, "1": 0.0, "2": 0.5, "3": 0.5}},
    )
    return JevDecision(**(fields | changes))


def test_copies_cannot_displace_distinct_evidence_or_borrow_issuer_support():
    linked = []
    for idx, kind in enumerate(["sec_8k", "fed_policy", "sec_8k", "sec_8k", "sec_8k"]):
        source, row = eligible_pair(kind)
        row.id, row.revision, row.origin = idx, 1, FEEDS[kind][0]
        row.excerpt = ["same", "Same  ", "other", "different", "same"][idx]
        linked.append((row, source))
    direct = {i: {"a"} for i in range(4)} | {4: {"b"}}
    result = research_inputs("news", reversed(linked), direct, {"a", "b"}, NOW)
    assert [o["id"] for o in result.payload["evidence"]] == [0, 2, 3]
    assert result.payload["issuer_ids"] == ["a"]
    assert result.issuer_support == {"a": 1, "b": 1}
    assert result.qualified_ids == {0, 2, 3, 4}
    linked[0][1].enabled = False
    result = research_inputs("news", linked, direct, {"a", "b"}, NOW)
    assert result.payload["evidence"][0]["id"] == 1


def test_legacy_truncated_observations_are_never_assumed_identical():
    _, row = eligible_pair()
    row.id, row.excerpt = 12, "x" * 8000
    assert observation_key(row) == 12


def check(source, observation, **changes):
    return review_eligibility(
        source,
        observation,
        **{
            "member_issuer_ids": {"issuer-1"},
            "direct_issuer_ids": {"issuer-1"},
            "now": NOW,
            **changes,
        },
    )


def test_five_feed_gate_rejects_private_spoofed_future_and_unverified_events():
    for kind in FEEDS:
        source, observation = eligible_pair(kind)
        assert check(source, observation).eligible
        observation.metadata_json = {**observation.metadata_json, "historical_partial": True}
        assert check(source, observation).reason == "historical_backfill"
        observation.metadata_json.pop("historical_partial")
        observation.observed_at = NOW + timedelta(seconds=1)
        assert not check(source, observation).eligible
        observation.observed_at = NOW
        observation.url = observation.url.replace("https://", "https://attacker.example/")
        assert not check(source, observation).eligible
        source.owner_user_id = 10
        assert approved_source(source) is None
    source, observation = eligible_pair()
    assert not check(source, observation, direct_issuer_ids={"other"}).eligible
    observation.metadata_json["filing_items"] = ["8.01"]
    assert check(source, observation).reason == "filing_item_not_eligible"
    source.config["research_review_kind"] = []
    assert approved_source(source) is None


def test_materiality_is_expected_value_not_urgency_or_return_probability():
    assert validated_materiality(decision())[0] == 2.5
    assert validated_materiality(decision(delivery="ignore"))[0] == 2.5
    for invalid in (
        decision(materiality=1.0),
        decision(probabilities={"materiality": {"0": 0.0, "1": 0.0, "2": 0.2, "3": 0.2}}),
        decision(provider="jev"),
    ):
        with pytest.raises(ValueError):
            validated_materiality(invalid)


def test_budget_reservation_and_cache_include_exact_evidence():
    assert request_reservation({"text": "evidence"}, 0.05) == Decimal("0.05")
    assert request_reservation({"text": "很" * 10000}, 0) > 0
    assert input_digest({"a": 1, "b": 2}) == input_digest({"b": 2, "a": 1})
    assert input_digest({"a": 1}) != input_digest({"a": 2})
    with pytest.raises(ValueError):
        request_reservation({}, float("nan"))


@pytest.mark.asyncio
async def test_disabled_scoring_never_opens_database_or_client():
    def forbidden():
        raise AssertionError("Disabled scoring touched the database")

    service = ResearchScoringService(forbidden, SimpleNamespace(research_decisions_enabled=False))
    assert await service.process_once() == {"disabled": 1}
    assert await service.assess(1) == "disabled"


def test_company_maximum_industry_breadth_and_incomplete_coverage():
    members = [{"issuer_id": str(i), "industry": "chips"} for i in range(6)]

    def event(identifier, issuer, score, sources=1):
        return {
            "event_id": identifier,
            "issuer_ids": [issuer],
            "materiality": score,
            "status": "active",
            "independent_sources": sources,
            "known_timestamp": 1,
        }

    events = [
        event(1, "0", 2.5),
        event(2, "0", 2.5),
        event(3, "1", 2.5, 2),
        event(4, "2", 3) | {"status": "retracted"},
    ]
    companies, industries = aggregate_companies(
        members, events, checked_ids={str(i) for i in range(6)}
    )
    assert companies[0]["materiality"] == 2.5
    assert companies[2]["materiality"] is None
    assert industries[0]["breadth"] == 2 / 6
    assert industries[0]["companies"][0]["issuer_id"] == "1"
    _, partial = aggregate_companies(members, events, checked_ids={"0", "1"})
    assert partial[0]["breadth"] is None
    assert partial[0]["checked"] == 2


def test_feed_override_cannot_impersonate_an_official_source():
    from news_agent.v2.eligibility import approved_source

    source, _ = eligible_pair()
    assert approved_source(source) == "sec_8k"
    source.config["feed_url"] = "https://example.org/feed"
    assert approved_source(source) is None


@pytest.mark.asyncio
async def test_queued_alert_is_checked_again_after_source_revocation(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from news_agent.alerts.evidence import ArticleEvidence
    from news_agent.alerts.storage import AlertRepository

    source, observation = eligible_pair("fed_policy")
    source.name, source.provider, source.trust_score, source.category = (
        "Federal Reserve", "rss", 0.95, "markets"
    )
    record = ArticleEvidence(
        article_id="42", revision=1, url=observation.url, title=observation.title,
        published_at=NOW, first_seen_at=NOW, source_name=source.name,
        provider=source.provider, trust_score=source.trust_score, primary_source=True,
        category=source.category,
    )
    article = SimpleNamespace(
        source_id=source.id,
        source_verified=True,
        id=42,
        revision=1,
        url=record.url,
        related_tickers=[],
        category=source.category,
        title=observation.title,
        published_at=NOW,
        created_at=NOW,
        extracted_text="Public notice",
        provider_metadata={},
    )
    rows = Mock()
    rows.all.return_value = [(article, source)]
    session = AsyncMock()
    session.execute.return_value = rows
    repo = AlertRepository(session)
    assert await repo.current_evidence([record], now=NOW)
    source.enabled = False
    assert not await repo.current_evidence([record], now=NOW)


def test_unassessed_direct_events_remain_visible_without_breadth_or_materiality():
    members = [{"issuer_id": str(i), "industry": "chips"} for i in range(6)]
    event = {
        "event_id": 7,
        "issuer_ids": ["0"],
        "materiality": None,
        "status": "active",
        "independent_sources": 1,
        "known_timestamp": 1,
    }
    companies, industries = aggregate_companies(members, [event], checked_ids=set("012345"))
    assert companies[0]["event_ids"] == [7]
    assert companies[0]["materiality"] is None
    assert not companies[0]["checked"]
    assert industries[0]["companies"] == [companies[0]]
    assert industries[0]["breadth"] is None
    assert industries[0]["highest_materiality"] is None
    assert industries[0]["affected"] == 0


def test_theme_growth_requires_two_complete_windows_and_nonzero_baseline():
    from datetime import UTC, datetime, timedelta

    from news_agent.v2.projection import theme_growth

    now = datetime.now(UTC)
    times = [now - timedelta(hours=n) for n in range(335,0,-1)]
    assert theme_growth(3,2,times,now) == (0.5,None)
    assert theme_growth(3,0,times,now) == (None,"no_prior_events")
    assert theme_growth(3,2,times[2:],now)[0] is None


def test_qualified_support_precedes_unreviewed_mentions_without_imputing_scores():
    members = [{"issuer_id": str(i), "industry": "chips"} for i in range(3)]
    event = {
        "event_id": 1, "issuer_ids": ["0", "1"], "review_eligible": True,
        "eligible_issuer_ids": ["1"], "issuer_support": {"1": 1},
        "status": "active", "independent_sources": 20, "known_timestamp": 20,
        "materiality": None,
    }
    second = event | {
        "event_id": 2, "issuer_ids": ["2"], "eligible_issuer_ids": ["2"],
        "issuer_support": {"2": 2}, "known_timestamp": 1, "independent_sources": 2,
    }
    third = event | {
        "event_id": 3, "issuer_ids": ["1"], "review_eligible": False, "materiality": 3,
    }
    companies, industries = aggregate_companies(members, [third, event, second], checked_ids=set())
    assert [c["issuer_id"] for c in industries[0]["companies"]] == ["2", "1", "0"]
    assert companies[1]["event_ids"] == [1, 3]
    assert all(c["materiality"] is None for c in companies)
    assert industries[0]["breadth"] is None
