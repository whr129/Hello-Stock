"""Ranking metrics must retain omissions and distinguish model and fallback output."""


from news_agent.evaluation.discovery.ranking import score


def case(**changes):
    labels = {
        "block_id": "week-1",
        "eligible": {"a": False, "b": True, "c": True},
        "expected_corrections": ["withdrawn"],
        "k": 2,
    }
    observed = {
        "shortlist": ["a", "b", "c"],
        "b": ["a", "b"],
        "c": ["b", "c"],
        "c_mode": "model",
        "b_corrections": ["withdrawn"],
        "c_corrections": ["withdrawn"],
    }
    observed.update(changes)
    return labels, observed


def test_fallback_credit_belongs_only_to_deployed_mix():
    result = score([case(c=["a", "b"], c_mode="fallback")])
    assert result["c_ndcg_at_2"] == result["b_ndcg_at_2"]
    assert result["c_model_ndcg_at_2"] is None
    assert result["c_fallback_cases"] == 1
    assert result["paired_model_cases"] == 0
    assert score([case(c_mode="fallback")])["c_invalid_cases"] == 1
    assert score([case(c=["a", "b"], c_mode="fallback", c_corrections=[])])["c_invalid_cases"] == 1


def test_uncertainty_counts_independent_blocks_and_is_seeded():
    repeated = [case() for _ in range(20)]
    assert score(repeated)["paired_blocks"] == 1
    assert score(repeated)["paired_delta_ci95_low"] is None
    for index, (label, _) in enumerate(repeated):
        label["block_id"] = f"block-{index // 2}"
    result = score(repeated)
    assert result["paired_blocks"] == 10
    assert result["paired_delta_ci95_low"] == result["paired_block_delta"]
    assert result == score(repeated)
