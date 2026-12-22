import pytest

from news_agent.agent.router import (
    extract_stock_symbols,
    parse_message,
    route_request,
    skills_response,
)


@pytest.mark.parametrize(
    ("message", "capability"),
    [("/refresh", "scheduler_admin"), ("/skills", "skills"), ("/resources", "resource_inventory")],
)
def test_news_commands_route_to_the_correct_capability(message, capability) -> None:
    command, args, intent = parse_message(message)
    route = route_request(intent, command=command, args=args)
    assert route.agents == ("news",)
    assert route.capabilities == (capability,)


def test_ticker_extraction_ignores_acronyms_but_keeps_explicit_symbols() -> None:
    assert extract_stock_symbols("AI CEO research for GooG") == ["GOOG"]


def test_skills_response_is_compact_and_includes_pipeline_trigger() -> None:
    response = skills_response()

    assert "Source packs: /sourcepack [category]" in response
    assert "/refresh [market_prices|breaking_resources|daily_resources|all]" in response
    assert "/refresh prices" in response
    assert "General web questions" not in response
