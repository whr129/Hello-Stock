from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.observability import runtime
from news_agent.settings import Settings


@pytest.mark.parametrize(
    "owner,daily,target,expected",
    [
        (42, 99, 42, "delivered"),
        (42, 99, 99, "skipped"),
        (42, 42, 0, "skipped"),
        (0, 0, -42, "skipped"),
        (0, 0, 42, "delivered"),
        (0, 42, 99, "skipped"),
    ],
)
async def test_runtime_alert_records_status_without_sending_to_other_chats(
    monkeypatch, owner, daily, target, expected
):
    settings = Settings(
        _env_file=None,
        telegram_bot_token="123:fake",
        telegram_owner_user_id=owner,
        daily_research_report_chat_id=daily,
        market_alert_chat_id=0,
        runtime_alert_telegram_chat_id=target,
    )
    session = AsyncMock()
    session.__aenter__.return_value = session
    repository = AsyncMock()
    bot = AsyncMock()
    monkeypatch.setattr(runtime, "RuntimeAlertRepository", lambda _: repository)
    monkeypatch.setattr(runtime, "Bot", Mock(return_value=bot))
    service = runtime.RuntimeAlertService(lambda: session, settings)

    await service.send_alert(run_id=1, message_text="test notification")

    if expected == "delivered":
        bot.send_message.assert_awaited_once_with(chat_id=target, text="test notification")
    else:
        bot.send_message.assert_not_awaited()
    repository.create.assert_awaited_once()
    assert repository.create.await_args.kwargs["status"] == expected
    session.commit.assert_awaited_once()
