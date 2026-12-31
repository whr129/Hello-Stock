from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.ingestion.market_impact import MarketImpactClassifier
from news_agent.settings import Settings


@pytest.mark.parametrize(
    "content,error,accepted,method",
    [
        pytest.param(
            '{"accepted": true, "confidence": 0.91, "reason": "supplier risk"}',
            None,
            True,
            "llm",
            id="accept",
        ),
        pytest.param(
            '{"accepted": "false", "confidence": 0.91, "reason": "not relevant"}',
            None,
            False,
            "deterministic_uncertain",
            id="invalid-boolean",
        ),
    ],
)
async def test_llm_classifies_uncertain_items(content, error, accepted, method) -> None:
    classifier = MarketImpactClassifier(
        Settings(openai_api_key="test", llm_market_impact_classification_enabled=True)
    )
    classifier.client.chat.completions.create = AsyncMock(
        return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        ),
        side_effect=error,
    )

    decision = await classifier.classify(
        title="Unclear update",
        text="Details were sparse.",
        category="general",
    )

    classifier.client.chat.completions.create.assert_awaited_once()
    assert decision.accepted is accepted
    assert decision.method == method
