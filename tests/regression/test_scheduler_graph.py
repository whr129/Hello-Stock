import pytest

from news_agent.graph.scheduler_graph import build_scheduler_graph
from news_agent.settings import Settings


class DummySchedulerNodes:
    def traced(self, step_name, func):
        del step_name
        return func

    def _step(self, state, name):
        return {
            **state,
            "metadata": {
                **state.get("metadata", {}),
                "steps": [*state.get("metadata", {}).get("steps", []), name],
            },
        }

    async def load_due_sources(self, state):
        return {
            **self._step(state, "load_due_sources"),
            "due_sources": [{"name": "Example"}],
            "due_tickers": ["AAPL"],
        }

    async def fetch_parallel(self, state):
        return {
            **self._step(state, "fetch_parallel"),
            "fetched_articles": [{"title": "Example headline"}],
        }

    async def normalize_dedupe(self, state):
        return {
            **self._step(state, "normalize_dedupe"),
            "saved_articles": [{"id": 1, "title": "Example headline"}],
        }

    async def embed_store(self, state):
        return self._step(state, "embed_store")

    async def precompute_summaries(self, state):
        return {**self._step(state, "precompute_summaries"), "summaries": ["Example summary"]}

    async def extract_mentions(self, state):
        state = self._step(state, "extract_mentions")
        return {**state, "metadata": {**state.get("metadata", {}), "mention_count": 1}}

    async def sector_enrichment(self, state):
        state = self._step(state, "sector_enrichment")
        return {**state, "metadata": {**state.get("metadata", {}), "sector_context_count": 1}}

    async def evidence_backfill(self, state):
        state = self._step(state, "evidence_backfill")
        return {
            **state,
            "metadata": {**state.get("metadata", {}), "signal_evidence_backfill_count": 1},
        }

    async def score_signals(self, state):
        state = self._step(state, "score_signals")
        return {**state, "metadata": {**state.get("metadata", {}), "signal_count": 1}}

    async def confidence_filter(self, state):
        state = self._step(state, "confidence_filter")
        return {**state, "metadata": {**state.get("metadata", {}), "confident_signal_count": 1}}

    async def cleanup_market_research(self, state):
        return self._step(state, "cleanup_market_research")

    async def retry_or_recover(self, state):
        state = self._step(state, "retry_or_recover")
        return {
            **state,
            "metadata": {**state.get("metadata", {}), "done": True},
        }


@pytest.mark.asyncio
async def test_scheduler_graph_runs_all_nodes(monkeypatch) -> None:
    monkeypatch.setattr(
        "news_agent.graph.scheduler_graph.SchedulerNodes",
        lambda session_factory, settings: DummySchedulerNodes(),
    )

    graph = build_scheduler_graph(session_factory=None, settings=Settings(openai_api_key=""))
    result = await graph.ainvoke({"job_type": "test", "errors": [], "metadata": {}})

    assert result["summaries"] == ["Example summary"]
    assert result["metadata"]["done"] is True
    assert result["metadata"]["steps"] == [
        "load_due_sources",
        "fetch_parallel",
        "normalize_dedupe",
        "embed_store",
        "precompute_summaries",
        "extract_mentions",
        "sector_enrichment",
        "evidence_backfill",
        "score_signals",
        "confidence_filter",
        "cleanup_market_research",
        "retry_or_recover",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reports,capture,scheduled,skip_legacy",
    [(True, True, True, True), (True, True, False, False),
     (False, True, True, False), (True, False, True, False)],
)
async def test_scheduled_v2_capture_preserves_manual_and_opt_in_paths(
    monkeypatch, reports, capture, scheduled, skip_legacy,
):
    monkeypatch.setattr(
        "news_agent.graph.scheduler_graph.SchedulerNodes",
        lambda session_factory, settings: DummySchedulerNodes(),
    )
    settings = Settings(
        _env_file=None, openai_api_key="", v2_reports_enabled=reports,
        change_capture_enabled=capture,
    )
    graph = build_scheduler_graph(session_factory=None, settings=settings)
    result = await graph.ainvoke({
        "job_type": "breaking_resources", "errors": [],
        "metadata": {"scheduled": scheduled},
    })
    steps = result["metadata"]["steps"]
    assert steps[-1] == "retry_or_recover"
    assert result["metadata"]["done"] is True
    if skip_legacy:
        assert steps == [
            "load_due_sources", "fetch_parallel", "normalize_dedupe", "retry_or_recover",
        ]
        assert not result.get("summaries")
    else:
        assert "embed_store" in steps
        assert "cleanup_market_research" in steps
        assert result["summaries"]


@pytest.mark.asyncio
async def test_failed_node_finishes_job_and_runtime(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from news_agent.graph.nodes import SchedulerNodes

    job = SimpleNamespace(id=7)
    session = AsyncMock()
    session.get.return_value = job
    session.__aenter__.return_value = session
    repo = SimpleNamespace(finish=AsyncMock())
    monkeypatch.setattr("news_agent.graph.nodes.JobRepository", lambda session: repo)
    node = SchedulerNodes.__new__(SchedulerNodes)
    node.session_factory = MagicMock(return_value=session)
    node.trace_service = AsyncMock()
    node.trace_service.ensure_run.return_value = 12
    node.trace_service.start_step.return_value = 13
    node.report_service = AsyncMock()
    node.alert_service = AsyncMock()
    failing = AsyncMock(side_effect=ValueError("capture failed"))
    with pytest.raises(ValueError, match="capture failed"):
        await node.traced("normalize_dedupe", failing)({
            "job_id": 7, "job_type": "breaking_resources", "errors": [],
        })
    repo.finish.assert_awaited_once_with(job, status="failed", error_message="capture failed")
    session.commit.assert_awaited_once()
    node.trace_service.finish_run.assert_awaited_once_with(
        12, status="failed", summary="capture failed",
    )
    node.report_service.record.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("errors", [[], ["source unavailable"]])
async def test_capture_completion_finishes_job_and_trace(monkeypatch, errors):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from news_agent.graph.nodes import SchedulerNodes

    job = SimpleNamespace(id=7)
    session = AsyncMock()
    session.get.return_value = job
    session.__aenter__.return_value = session
    repo = SimpleNamespace(finish=AsyncMock())
    monkeypatch.setattr("news_agent.graph.nodes.JobRepository", lambda session: repo)
    node = SchedulerNodes.__new__(SchedulerNodes)
    node.session_factory = MagicMock(return_value=session)
    node.trace_service = AsyncMock()
    node.trace_service.ensure_run.return_value = 12
    node.trace_service.start_step.return_value = 13
    node.report_service = AsyncMock()
    node.alert_service = AsyncMock()
    result = await node.traced("retry_or_recover", node.retry_or_recover)({
        "job_id": 7, "job_type": "breaking_resources", "errors": errors,
        "metadata": {"scheduled": True},
    })
    status = "completed_with_errors" if errors else "completed"
    repo.finish.assert_awaited_once_with(
        job, status=status, error_message="\n".join(errors) if errors else None,
    )
    session.commit.assert_awaited_once()
    assert node.trace_service.finish_run.await_args.kwargs["status"] == status
    assert node.report_service.record.await_args.kwargs["status"] == status
    assert result["errors"] == errors
