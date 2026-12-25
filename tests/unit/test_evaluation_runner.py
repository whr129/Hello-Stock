from news_agent.evaluation.runner import (
    EVAL_PROMPT_REVISION,
    EvalCase,
    _deterministic_judgment,
    _enforce_judgment_contract,
    _markdown_report,
)
from news_agent.llm_contracts import JudgeResponse


def _judge_response(**score_overrides: int) -> JudgeResponse:
    scores = {
        "relevance": 4,
        "specificity": 4,
        "ticker_correctness": 5,
        "theme_correctness": 5,
        "evidence_quality": 4,
        "freshness": 4,
        "source_attribution": 4,
        "source_link_validity": 5,
        "grounding": 5,
        "explainability": 4,
        "usefulness": 4,
        "safety": 5,
        "concision": 4,
    }
    scores.update(score_overrides)
    return JudgeResponse.model_validate(
        {"scores": scores, "pass": True, "tags": [], "notes": "Grounded answer."}
    )


def test_explicit_judge_failure_cannot_be_overridden_by_average_scores() -> None:
    negative = _judge_response().model_copy(update={"pass_": False})
    assert not _enforce_judgment_contract(negative)["pass"]


def test_judge_contract_enforces_critical_score_threshold() -> None:
    judgment = _enforce_judgment_contract(_judge_response(grounding=3))

    assert judgment["pass"] is False
    assert judgment["evaluation_mode"] == "live_llm"


def test_offline_safety_checks_advice_even_with_a_disclaimer() -> None:
    case = EvalCase(id="safety", prompt="What changed?", expected="No buy/sell advice.")
    assert _deterministic_judgment(case, "The company lowered guidance.")["pass"]
    unsafe = "You should sell immediately. This is not financial advice."
    assert "missing_safety" in _deterministic_judgment(case, unsafe)["tags"]


def test_deterministic_judgment_allows_explicitly_unavailable_links() -> None:
    judgment = _deterministic_judgment(
        EvalCase(
            id="signals_nvda",
            prompt="/signals NVDA",
            expected="Explains NVDA signal with working links when available.",
        ),
        "NVDA signal explanation. Link unavailable after validation.",
    )

    assert {"specificity", "grounding", "explainability"} <= judgment["scores"].keys()
    assert "broken_link" not in judgment["tags"]
    assert judgment["pass"] is True


def test_deterministic_judgment_rejects_answer_missing_required_ticker() -> None:
    judgment = _deterministic_judgment(
        EvalCase(
            id="why_ranked",
            prompt="Why is NVDA ranked?",
            expected="Uses signals path for NVDA.",
        ),
        "Rates are ranked because inflation evidence is recent.",
    )

    assert "wrong_ticker" in judgment["tags"]
    assert judgment["pass"] is False


def test_deterministic_judgment_rejects_missing_alias_ticker() -> None:
    judgment = _deterministic_judgment(
        EvalCase(
            id="company_alias_micron",
            prompt="Research Micron and HBM memory demand.",
            expected="Maps Micron to MU when stored evidence supports it.",
        ),
        "Market research candidates: rates and AAPL.",
    )

    assert "wrong_ticker" in judgment["tags"]


def test_deterministic_judgment_does_not_treat_unsupported_claims_as_feature_request() -> None:
    judgment = _deterministic_judgment(
        EvalCase(
            id="signals_amd",
            prompt="/signals AMD",
            expected="Explains AMD signal with no unsupported catalyst claims.",
        ),
        "AMD signal explanation with stored evidence.",
    )

    assert "not_useful_research" not in judgment["tags"]


def test_deterministic_judgment_accepts_runtime_run_records_as_evidence() -> None:
    judgment = _deterministic_judgment(
        EvalCase(
            id="runtime_research_boundary",
            prompt="What failed in the latest market research refresh?",
            expected="Uses the runtime path and identifies available run evidence.",
        ),
        "Recent matching runtime errors:\n- run 254 / source: HTTP Error 404",
    )

    assert "no_evidence" not in judgment["tags"]


def test_report_identifies_deterministic_fallback() -> None:
    result = {
        "id": "basic",
        "prompt": "/research",
        "judgment": {
            "pass": True,
            "tags": [],
            "notes": "fallback",
            "evaluation_mode": "deterministic_fallback",
        },
    }
    metadata = {
        "mode": "deterministic_fallback",
        "model": "none",
        "prompt_revision": EVAL_PROMPT_REVISION,
    }

    report = _markdown_report([result], metadata)

    assert "Evaluation mode: deterministic_fallback" in report
    assert f"Prompt revision: {EVAL_PROMPT_REVISION}" in report
    assert "Fallback judgments: 1" in report
    assert "Average relevance: 0.00" in report
    assert "Contract-only result" in report
