import argparse
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.alerts import cli
from news_agent.settings import Settings

SECRET = "do-not-print-test-key"


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (200, {"data": {"label": SECRET}}, "valid"),
        (401, {"error": {"message": "expired " + SECRET}}, "unauthorized"),
    ],
)
def test_cli_credentials_never_print_response_or_token(monkeypatch, capsys, status, body, expected):
    response = Mock(status_code=status, json=Mock(return_value=body))
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get.return_value = response
    monkeypatch.setattr(cli.httpx, "AsyncClient", Mock(return_value=client))
    monkeypatch.setattr(
        cli, "get_settings", lambda: Settings(_env_file=None, openrouter_api_key=SECRET)
    )
    with pytest.raises(SystemExit) as error:
        cli.main(["check-credentials"])
    output = capsys.readouterr().out
    assert SECRET not in output
    assert json.loads(output)["status"] == expected
    assert error.value.code == (0 if expected == "valid" else 2)
    assert client.get.call_args.args == ("https://openrouter.ai/api/v1/key",)
    assert client.get.call_args.kwargs["headers"]["Authorization"] == f"Bearer {SECRET}"


async def test_cleanup_only_disables_confirmed_sources():
    bad = SimpleNamespace(enabled=True, config={"quarantined_http_status": 401})
    good = SimpleNamespace(enabled=True, config={"last_error": "401"})
    session = AsyncMock()
    session.__aenter__.return_value = session
    session.execute.return_value = Mock(scalars=Mock(return_value=[bad, good]))
    result = await cli.cleanup_unauthorized(lambda: session, write=True)
    assert result["matched"] == 1
    assert result["disabled"] == 1
    assert not bad.enabled
    assert good.enabled
    assert session.commit.await_count == 1


async def test_once_disabled_does_not_open_database(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(cli, "create_session_factory", factory)
    code, report = await cli.run(
        argparse.Namespace(command="once"), Settings(_env_file=None, market_alerts_enabled=False)
    )
    assert code == 2 and report["status"] == "disabled"
    factory.assert_not_called()


async def test_once_closes_service_and_database_when_collection_fails(monkeypatch):
    engine = SimpleNamespace(dispose=AsyncMock())
    factory = SimpleNamespace(kw={"bind": engine})
    service = SimpleNamespace(
        aclose=AsyncMock(),
        process_once=AsyncMock(),
        settings=Settings(_env_file=None, market_alerts_enabled=True),
    )
    collector = SimpleNamespace(collect_once=AsyncMock(side_effect=RuntimeError("failure")))
    monkeypatch.setattr(cli, "create_session_factory", lambda settings: factory)
    monkeypatch.setattr(cli, "MarketAlertService", lambda factory, settings: service)
    monkeypatch.setattr(cli, "FastNewsCollector", lambda factory, settings: collector)
    with pytest.raises(RuntimeError):
        await cli.run(
            argparse.Namespace(command="once"), Settings(_env_file=None, market_alerts_enabled=True)
        )
    service.aclose.assert_awaited_once()
    engine.dispose.assert_awaited_once()
    service.process_once.assert_not_awaited()


async def test_openai_preflight_uses_synthetic_decision_without_database(monkeypatch):
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.assess.return_value = SimpleNamespace(usage=SimpleNamespace(cost_usd=0.0001))
    constructor = Mock(return_value=client)
    monkeypatch.setattr(cli, "OpenAIDecisionClient", constructor)
    database = Mock(side_effect=AssertionError("must not open database"))
    monkeypatch.setattr(cli, "create_session_factory", database)
    settings = Settings(_env_file=None, openai_api_key=SECRET)
    profile = Mock(
        return_value=settings.model_copy(
            update={"market_alert_decision_provider": "jev"},
        )
    )
    monkeypatch.setattr(cli, "resolve_alert_settings", profile)
    code, report = await cli.run(
        argparse.Namespace(command="check-credentials", provider="openai"),
        settings,
    )
    assert code == 0 and report["status"] == "valid"
    assert report["provider"] == "openai"
    assert report["paid_model_request"] is True
    assert report["estimated_cost_usd"] == 0.0001
    assert SECRET not in json.dumps(report)
    constructor.assert_called_once_with(SECRET)
    assert client.assess.call_args.args[0]["evidence"] == []
    client.assess.assert_awaited_once()
    client.__aexit__.assert_awaited_once()
    profile.assert_called_once_with(settings)
    database.assert_not_called()


async def test_openai_missing_key_makes_no_request(monkeypatch):
    constructor = Mock()
    monkeypatch.setattr(cli, "OpenAIDecisionClient", constructor)
    code, report = await cli.check_credentials(
        Settings(
            _env_file=None,
            openai_api_key="",
            market_alert_decision_provider="openai",
        )
    )
    assert code == 2 and report["status"] == "missing"
    assert report["paid_model_request"] is False
    constructor.assert_not_called()
