import pytest

from news_agent.research.link_validation import validate_candidate_links
from news_agent.research.schemas import CandidateExplanation


@pytest.mark.parametrize(
    ("trust", "source", "available", "expected"),
    [
        ("0.95", "official", True, "strong"),
        ("0.949", "official", True, "developing"),
        ("0.99", "official", False, "weak"),
    ],
)
async def test_single_direct_source_retains_trust_and_availability_gates(
    trust,
    source,
    available,
    expected,
) -> None:
    candidate = CandidateExplanation(
        ticker="NVDA",
        theme=None,
        rank=1,
        total_score=80,
        components={},
        evidence=[
            {
                "article_url": "https://example.com/report",
                "source_family": source,
                "trust_score": trust,
            }
        ],
        weak_evidence=[],
        evidence_strength="strong",
    )

    (checked,) = await validate_candidate_links([candidate], checker=lambda url: available)

    status = "available" if available else "unavailable"
    assert checked.evidence[0]["article_url_status"] == checked.evidence[0]["link_status"] == status
    assert checked.linked_source_count == int(available)
    assert checked.evidence_strength == expected
