from langgraph.graph import END, StateGraph
from sqlalchemy.ext.asyncio import async_sessionmaker

from news_agent.graph.nodes import SchedulerNodes, scheduled_capture_only
from news_agent.graph.state import SchedulerState
from news_agent.settings import Settings


def build_scheduler_graph(session_factory: async_sessionmaker, settings: Settings):
    nodes = SchedulerNodes(session_factory, settings)
    graph = StateGraph(SchedulerState)

    graph.add_node("load_due_sources", nodes.traced("load_due_sources", nodes.load_due_sources))
    graph.add_node("fetch_parallel", nodes.traced("fetch_parallel", nodes.fetch_parallel))
    graph.add_node("normalize_dedupe", nodes.traced("normalize_dedupe", nodes.normalize_dedupe))
    graph.add_node("embed_store", nodes.traced("embed_store", nodes.embed_store))
    graph.add_node(
        "precompute_summaries",
        nodes.traced("precompute_summaries", nodes.precompute_summaries),
    )
    graph.add_node("extract_mentions", nodes.traced("extract_mentions", nodes.extract_mentions))
    graph.add_node("sector_enrichment", nodes.traced("sector_enrichment", nodes.sector_enrichment))
    graph.add_node("evidence_backfill", nodes.traced("evidence_backfill", nodes.evidence_backfill))
    graph.add_node("score_signals", nodes.traced("score_signals", nodes.score_signals))
    graph.add_node("confidence_filter", nodes.traced("confidence_filter", nodes.confidence_filter))
    graph.add_node(
        "cleanup_market_research",
        nodes.traced("cleanup_market_research", nodes.cleanup_market_research),
    )
    graph.add_node("retry_or_recover", nodes.traced("retry_or_recover", nodes.retry_or_recover))

    graph.set_entry_point("load_due_sources")
    graph.add_edge("load_due_sources", "fetch_parallel")
    graph.add_edge("fetch_parallel", "normalize_dedupe")
    graph.add_conditional_edges(
        "normalize_dedupe",
        lambda state: (
            "retry_or_recover" if scheduled_capture_only(settings, state) else "embed_store"
        ),
        ["retry_or_recover", "embed_store"],
    )
    graph.add_edge("embed_store", "precompute_summaries")
    graph.add_edge("precompute_summaries", "extract_mentions")
    graph.add_edge("extract_mentions", "sector_enrichment")
    graph.add_edge("sector_enrichment", "evidence_backfill")
    graph.add_edge("evidence_backfill", "score_signals")
    graph.add_edge("score_signals", "confidence_filter")
    graph.add_edge("confidence_filter", "cleanup_market_research")
    graph.add_edge("cleanup_market_research", "retry_or_recover")
    graph.add_edge("retry_or_recover", END)

    return graph.compile()
