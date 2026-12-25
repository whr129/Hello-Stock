from news_agent.settings import get_settings


def contains_financial_advice_terms(text: str) -> bool:
    lowered = text.lower()
    terms = get_settings().financial_advice_terms.split(",")
    return any(term.strip().lower() in lowered for term in terms if term.strip())


def enforce_financial_guardrails(text: str) -> str:
    if contains_financial_advice_terms(text):
        return (
            "I cannot provide buy/sell recommendations. I can summarize facts, price movement, "
            "news context, and technical indicators for informational use."
        )

    return text
