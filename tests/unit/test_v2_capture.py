from datetime import UTC, datetime
from types import SimpleNamespace

from news_agent.v2.models import MarketObservation
from news_agent.v2.theme_candidates import group_news


async def test_capture_rejects_wrong_provider_dimension_before_legacy_padding():
    from unittest.mock import AsyncMock

    from news_agent.memory.embeddings import EmbeddingService

    service = EmbeddingService(SimpleNamespace(openai_api_key="", embedding_model="example"))
    result = SimpleNamespace(data=[SimpleNamespace(embedding=[1.0])])
    service.client = SimpleNamespace(
        embeddings=SimpleNamespace(create=AsyncMock(return_value=result))
    )
    assert await service.embed_text("test", exact_dimension=True) == []
    assert len(await service.embed_text("test")) == 1536


def test_theme_shortlist_does_not_merge_conflicting_or_truncated_claims():
    body = "Orion shipped $5 million of memory chips to a customer for the first time."
    rows = [
        (
            MarketObservation(
                id=i,
                title=f"Orion ships HBM {suffix}".strip(),
                excerpt=text,
                origin=f"host{i}.example",
                published_at=datetime(2026, 1, 1, tzinfo=UTC),
                metadata_json=meta,
                revision=1,
            ),
            ["orion", "ship", "hbm"],
        )
        for i, (suffix, text, meta) in enumerate(
            (
                ("", body, {}),
                ("today", body, {"fiscal_period": "Q2"}),
                ("today", body.replace("$5", "$6"), {}),
                ("", "x" * 8000, {}),
                ("", "x" * 8000, {}),
                ("today", body.replace("shipped", "has not shipped"), {}),
            )
        )
    ]
    _, stats = group_news(rows, {}, {"memory chips": ("hbm",)})
    assert stats["shortlisted"] > 0
    assert stats["exact_copies"] == stats["hybrid_copies"] == 0
    for i, (row, _) in enumerate(rows):
        row.title, row.excerpt = f"Orion ships HBM batch {i}", body
    leads, _ = group_news(rows, {}, {"memory chips": ("hbm",)})
    assert not leads
