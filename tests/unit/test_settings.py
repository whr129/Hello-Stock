

from news_agent.settings import Settings


def test_settings_diagnostics_omit_credentials() -> None:
    settings = Settings(
        _env_file=None,
        telegram_bot_token="private-telegram-test-value",
        openai_api_key="private-openai-test-value",
        openrouter_api_key="private-openrouter-test-value",
        database_url="postgresql+asyncpg://user:private-db-test-value@localhost/db",
        alpha_vantage_api_key="private-alpha-test-value",
        finnhub_api_key="private-finnhub-test-value",
        polygon_api_key="private-polygon-test-value",
    )
    assert "private-" not in repr(settings)
