import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.research import agents
from news_agent.research.agents import ResearchSubagent
from news_agent.research.schemas import CompanyResearchPacket, ResearchWebEvidence
from news_agent.settings import Settings
from news_agent.storage.models import MarketSignalSnapshot


async def test_signals_without_ticker_returns_usage_without_research_report() -> None:
    agent = ResearchSubagent(session_factory=None, settings=Settings(openai_api_key=""))

    result = await agent.run(
        {
            "command": "/signals",
            "args": [],
            "message_text": "/signals",
        }
    )

    assert result["response"] == "Usage: /signals <ticker>"
    assert result["metadata"]["status"] == "missing_ticker"


@pytest.fixture
def signals(monkeypatch):
    repository = AsyncMock(spec=agents.MarketSignalRepository)
    repository.fetch_top_candidates.return_value = []
    repository.fetch_signal_history.return_value = []
    monkeypatch.setattr(agents, "MarketSignalRepository", lambda session: repository)
    return repository


async def test_signals_validates_and_saves_only_requested_ticker_evidence(signals) -> None:
    signals.fetch_signal_history.return_value = [
        MarketSignalSnapshot(id=1, ticker="MU", total_score=99),
        MarketSignalSnapshot(id=2, ticker="NVDA", total_score=78, evidence=[{"text": "Sales up"}]),
    ]
    agent = ResearchSubagent(AsyncMock, Settings(openai_api_key="", research_web_enabled=False))
    result = await agent.run(
        {"command": "/signals", "args": ["nvda"], "message_text": "/signals nvda"}
    )

    signals.fetch_signal_history.assert_awaited_once_with("NVDA", limit=10)
    assert result["metadata"]["plan"] == "stock_lookup"
    assert "NVDA signal explanation" in result["response"]
    assert "Score: 78" in result["response"]
    signals.update_snapshot_evidence.assert_awaited_once_with(
        2, [{"text": "Sales up", "article_url_status": "missing", "link_status": "missing"}]
    )


async def test_research_command_runs_extended_pipeline(monkeypatch, signals) -> None:
    extract = AsyncMock(return_value=2)
    enrich = AsyncMock(return_value=3)
    backfill = AsyncMock(return_value=4)

    async def score(session, settings):
        extract.assert_awaited_once()
        enrich.assert_awaited_once()
        backfill.assert_awaited_once()
        return 5

    monkeypatch.setattr(agents, "extract_market_mentions", extract)
    monkeypatch.setattr(agents, "enrich_market_sectors", enrich)
    monkeypatch.setattr(agents, "backfill_signal_evidence_links", backfill)
    monkeypatch.setattr(agents, "score_market_signals", score)
    monkeypatch.setattr(agents, "count_confident_signal_context", AsyncMock(return_value=6))
    monkeypatch.setattr(agents, "prune_market_research_data", AsyncMock(return_value=7))
    agent = ResearchSubagent(AsyncMock, Settings(openai_api_key=""))

    result = await agent.run(
        {
            "command": "/research",
            "args": ["semiconductor"],
            "message_text": "/research semiconductor AI infrastructure",
        }
    )

    signals.fetch_top_candidates.assert_awaited_once()
    metadata = result["metadata"]
    assert metadata["plan"] == "deep_research"
    assert metadata["mention_count"] == 2
    assert metadata["sector_context_count"] == 3
    assert metadata["signal_evidence_backfill_count"] == 4
    assert metadata["signal_count"] == 5
    assert metadata["confident_signal_count"] == 6
    assert metadata["pruned_count"] == 7
    assert {"AI", "AI infrastructure", "semiconductors"} <= set(metadata["sectors"])


async def test_research_agent_llm_loop_feeds_web_enrichment(signals) -> None:
    tool_call = SimpleNamespace(
        id="call-1",
        function=SimpleNamespace(
            name="company_web_research",
            arguments=json.dumps({"companies": [{"ticker": "NVDA"}]}),
        ),
    )
    messages = [
        SimpleNamespace(content=None, tool_calls=[tool_call]),
        SimpleNamespace(content="gathered context", tool_calls=[]),
        SimpleNamespace(content="synthesized report", tool_calls=[]),
    ]

    completions = AsyncMock(
        side_effect=[SimpleNamespace(choices=[SimpleNamespace(message=m)]) for m in messages]
    )

    packet = CompanyResearchPacket(
        ticker="NVDA",
        company_name="NVIDIA",
        overview="NVIDIA designs accelerated-computing platforms.",
        identity_status="matched",
        as_of=datetime.now(UTC),
        status="complete",
        evidence=[
            ResearchWebEvidence(
                id="filing",
                ticker="NVDA",
                title="Nvidia filing",
                url="https://example.com/filing",
                canonical_url="https://example.com/filing",
                publisher="NVIDIA",
                source_kind="filing",
                source_tier=1,
                trust_score=1,
                primary=True,
                published_at=None,
                event_at=None,
                retrieved_at=datetime.now(UTC),
                summary="Primary filing evidence.",
            )
        ],
    )

    settings = Settings(_env_file=None, openai_api_key="test", research_web_enabled=True)
    agent = ResearchSubagent(AsyncMock, settings)
    agent.research_llm_client.chat.completions.create = completions
    agent.company_research.research_many = AsyncMock(return_value=[packet])

    result = await agent.run(
        {"command": "/candidates", "args": ["NVDA"], "message_text": "/candidates NVDA"}
    )

    for call in completions.await_args_list:
        assert call.kwargs["model"] == "gpt-6-luna"
        assert call.kwargs["reasoning_effort"] == "none"
    tool_result = completions.await_args_list[1].kwargs["messages"][-1]
    assert tool_result["role"] == "tool"
    assert packet.overview in tool_result["content"]
    assert packet.evidence[0].summary in tool_result["content"]
    assert result["metadata"]["plan"] == "candidate_ranking"
    assert result["response"] == "synthesized report"
    assert result["metadata"]["research_llm_used"] is True
    assert result["metadata"]["research_web_llm_packet_count"] == 1


def test_research_llm_is_disabled_when_web_research_is_disabled() -> None:
    agent = ResearchSubagent(
        session_factory=None,
        settings=Settings(openai_api_key="test", research_web_enabled=False),
    )

    assert agent.research_llm_client is None


async def test_research_llm_failure_preserves_deterministic_report(signals) -> None:
    agent = ResearchSubagent(AsyncMock, Settings(openai_api_key="test", research_web_enabled=True))
    agent.research_llm_client.chat.completions.create = AsyncMock(
        side_effect=RuntimeError("provider unavailable")
    )

    result = await agent.run({"command": "/candidates", "args": [], "message_text": "/candidates"})

    assert "No market attention candidates are available yet" in result["response"]
    assert result["metadata"]["research_llm_used"] is False


@pytest.mark.parametrize(
    ("name", "arguments", "reason"),
    [
        ("stored_signals", [], "arguments must be an object"),
        ("stored_signals", {"tickers": [123]}, "tickers must be an array of strings"),
        (
            "company_web_research",
            {"companies": {"ticker": "NVDA"}},
            "companies must be an array of objects",
        ),
        (
            "company_web_research",
            {"companies": [{"ticker": 123}]},
            "companies must contain objects with string fields",
        ),
    ],
)
async def test_research_tools_reject_malformed_arguments(name, arguments, reason) -> None:
    agent = ResearchSubagent(session_factory=None, settings=Settings(openai_api_key=""))

    content, packets = await agent._run_research_tool(name, arguments, None, {})

    assert content == f"Tool '{name}' failed: {reason}"
    assert packets == []


@pytest.mark.parametrize(("tickers", "expected"), [(["mu"], "MU"), ([], "NVDA")])
async def test_stored_signals_tool_uses_explicit_or_planned_tickers(signals, tickers, expected):
    agent = ResearchSubagent(AsyncMock, Settings(openai_api_key=""))
    plan = SimpleNamespace(entities=SimpleNamespace(tickers=["NVDA"]))

    content, packets = await agent._run_research_tool(
        "stored_signals", {"tickers": tickers}, plan, {}
    )

    signals.fetch_signal_history.assert_awaited_once_with(expected)
    assert "failed" not in content
    assert packets == []
