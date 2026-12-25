from news_agent.agent.guardrails import enforce_financial_guardrails


def test_guardrail_blocks_buy_sell_advice() -> None:
    response = enforce_financial_guardrails("You should buy TSLA now.")

    assert "cannot provide buy/sell recommendations" in response


def test_guardrail_preserves_factual_replies_verbatim() -> None:
    answer = "TSLA rose after earnings.\nThe source has not been verified."
    assert enforce_financial_guardrails(answer) == answer
