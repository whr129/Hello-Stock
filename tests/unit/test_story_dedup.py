from datetime import UTC, datetime, timedelta

from news_agent.v2.models import MarketObservation
from news_agent.v2.registry import Company, Registry
from news_agent.v2.theme_candidates import story_matches


def test_title_only_groups_require_matching_financial_claim_even_with_dense_similarity():
    registry = Registry(
        members=[
            Company(issuer_id="a", ticker="OCOR", name="Orion"),
            Company(issuer_id="b", ticker="SCOR", name="Sirius"),
        ]
    )
    now = datetime.now(UTC)
    title = "Orion raises Q3 revenue guidance to $5 billion"
    rewrite = "OCOR lifts third-quarter sales forecast to $5 billion"
    titles = [
        title,
        rewrite,
        rewrite.replace("$5", "$6"),
        rewrite.replace("third", "fourth"),
        rewrite.replace("lifts", "cuts"),
        rewrite.replace("OCOR", "Sirius"),
        rewrite.replace("$5", "-$5"),
        "Correction: " + title,
        rewrite.replace("lifts", "may lift"),
        rewrite,
        rewrite,
        rewrite,
    ]
    rows = [
        (
            MarketObservation(
                id=i,
                title=t,
                revision=2 if i == 9 else 1,
                observed_at=now + timedelta(hours=37 if i == 10 else 0),
                metadata_json={"fiscal_period": "2025"} if i == 11 else {},
            ),
            [],
        )
        for i, t in enumerate(titles)
    ]
    # No lexical overlap supplied. The local title vector must retrieve the first rewrite.
    groups, stats = story_matches(rows, {i: [0] for i in range(2, len(rows))}, registry)
    assert groups == {1: (0, "hybrid")}
    assert stats["hybrid_copies"] == 1
    assert stats["exact_copies"] == 0
