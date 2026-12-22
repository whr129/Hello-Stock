import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.research.extraction import (
    MentionExtractor,
    extract_themes,
    extract_tickers,
)
from news_agent.settings import Settings


def test_extracts_cashtag_ticker_and_theme() -> None:
    mentions = MentionExtractor().extract(
        text="$MU rallies as HBM memory chip demand grows for AI data center builds. $MU",
        related_tickers=["mu"],
        article_id=5,
        summary_id=8,
        source_id=3,
        source_family="market news",
        trust_score=0.8,
    )

    assert {(m.ticker, m.mention_count) for m in mentions} == {("MU", 2)}
    assert len({m.theme for m in mentions}) == len(mentions)
    assert {"AI", "AI infrastructure", "memory chips"} <= {mention.theme for mention in mentions}
    assert {(m.source_family, m.trust_score) for m in mentions} == {("market news", 0.8)}
    assert {(m.article_id, m.summary_id, m.source_id) for m in mentions} == {(5, 8, 3)}


def test_article_metadata_only_adds_tickers_in_the_market_universe() -> None:
    mentions = MentionExtractor(Settings(openai_api_key="")).extract(
        text="Supplier update.",
        related_tickers=["spx", "iuxx", "nvda"],
    )
    assert [(m.ticker, m.theme, m.mention_count) for m in mentions] == [("NVDA", None, 1)]


def test_ticker_and_theme_keywords_ignore_unrelated_words() -> None:
    text = "My CPA said the family should sell $V within a year."
    assert extract_tickers(text) == ["V"]
    assert "AI infrastructure" not in extract_themes(text)


def test_only_configured_bare_tickers_and_cashtags_enter_research() -> None:
    mentions = MentionExtractor(Settings(openai_api_key="")).extract(
        text="KB FD and INC appear alongside $SMCI and NVDA in SEC filings."
    )
    assert {m.ticker for m in mentions} == {"NVDA"}


def test_company_alias_maps_to_configured_ticker() -> None:
    mentions = MentionExtractor(Settings(openai_api_key="")).extract(
        text="Nvidia demand accelerated as cloud capex stayed focused on AI infrastructure."
    )

    assert {mention.ticker for mention in mentions} == {"NVDA"}
    assert "AI infrastructure" in {mention.theme for mention in mentions}


def test_custom_sectors_and_legacy_themes_are_extracted_together() -> None:
    extractor = MentionExtractor(
        Settings(
            openai_api_key="",
            market_research_sector_config='{"sector":["bespoke"]}',
            market_research_theme_config='{"legacy":["catalyst"]}',
        )
    )

    mentions = extractor.extract(text="Bespoke catalyst appears in supplier checks.")

    assert [(m.ticker, m.theme) for m in mentions] == [(None, "sector"), (None, "legacy")]


@pytest.mark.parametrize(
    ("text", "evidence", "expected"),
    [
        ("Supplier demand accelerated.", "Supplier demand", [("MU", "memory chips")]),
        (
            "HBM memory chip demand accelerated.",
            "HBM",
            [(None, "memory chips"), ("MU", "memory chips")],
        ),
        ("Supplier demand accelerated.", "Invented evidence", []),
    ],
    ids=["no-signal", "partial-signal", "unsupported-evidence"],
)
async def test_llm_mentions_require_evidence_in_the_article(text, evidence, expected) -> None:
    extractor = MentionExtractor(
        Settings(
            openai_api_key="test",
            llm_mention_extraction_enabled=True,
            market_research_sector_config='{"memory chips":["memory chip"]}',
        )
    )
    mention = {"ticker": "MU", "theme": "memory chips", "confidence": 0.9, "evidence": evidence}
    content = json.dumps({"mentions": [mention]})
    choice = SimpleNamespace(message=SimpleNamespace(content=content))
    extractor.client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(choices=[choice])
    )

    mentions = await extractor.extract_async(text=text)

    assert [(m.ticker, m.theme) for m in mentions] == expected
