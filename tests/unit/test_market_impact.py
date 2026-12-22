from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from news_agent.ingestion.market_impact import MarketImpactClassifier
from news_agent.settings import Settings


def test_deterministic_classifier_accepts_market_impact_categories_and_terms() -> None:
    classifier = MarketImpactClassifier(Settings(openai_api_key=""))

    earnings = classifier.classify_deterministic(
        title="Company raises guidance after earnings beat",
        text="Revenue and profit exceeded estimates.",
        category="earnings",
    )
    macro = classifier.classify_deterministic(
        title="Fed signals rates may stay high after CPI report",
        text="Treasury yields moved after the policy remarks.",
        category="general",
    )
    policy = classifier.classify_deterministic(
        title="White House expands semiconductor export controls",
        text="New regulation affects AI chip sales.",
        category="policy",
    )

    assert earnings.accepted is True
    assert macro.accepted is True
    assert policy.accepted is True


def test_deterministic_classifier_rejects_obvious_non_market_content() -> None:
    classifier = MarketImpactClassifier(Settings(openai_api_key=""))

    decision = classifier.classify_deterministic(
        title="Local sports tournament starts this weekend",
        text="The city tournament schedule was released.",
        category="general",
    )

    assert decision.accepted is False
    assert decision.method == "deterministic_reject"


def test_deterministic_classifier_rejects_personal_finance_before_category_acceptance() -> None:
    classifier = MarketImpactClassifier(Settings(openai_api_key=""))

    decision = classifier.classify_deterministic(
        title="I inherited a house. My CPA says I should sell within a year.",
        text="The plan is to sell it to another family member for the appraised value.",
        category="markets",
    )

    assert decision.accepted is False
    assert decision.method == "deterministic_reject"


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
            '{"accepted": false, "confidence": 0.88, "reason": "no stock relevance"}',
            None,
            False,
            "llm",
            id="reject",
        ),
        pytest.param(
            '{"accepted": "false", "confidence": 0.91, "reason": "not relevant"}',
            None,
            False,
            "deterministic_uncertain",
            id="invalid-boolean",
        ),
        pytest.param("", TimeoutError("timeout"), False, "llm_fallback", id="provider-failure"),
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
