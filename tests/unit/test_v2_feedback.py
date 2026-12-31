from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from news_agent.v2.feedback import handle_feedback, record_feedback, verified_delivery


@pytest.mark.parametrize(
    "change",
    [
        {"status": "unknown"},
        {"destination": 99},
        {"message_ids": [12]},
    ],
)
def test_feedback_rejects_unconfirmed_or_wrong_delivery(change):
    delivery = SimpleNamespace(status="delivered", destination=42, message_ids=[11])
    assert verified_delivery(delivery, user_id=42, chat_id=42, message_id=11, chat_type="private")
    delivery.__dict__.update(change)
    assert not verified_delivery(
        delivery, user_id=42, chat_id=42, message_id=11, chat_type="private"
    )


async def test_invalid_feedback_rating_never_accesses_database():
    session = SimpleNamespace(get=AsyncMock(), execute=AsyncMock())
    assert await record_feedback(
        session, delivery_id=1, user_id=42, chat_id=42,
        message_id=11, chat_type="private", rating="bad",
    ) == "invalid"
    session.get.assert_not_awaited()
    session.execute.assert_not_awaited()


@pytest.mark.parametrize(
    "enabled,chat_type,user_id,owner,daily",
    [
        (False, "private", 42, 42, 0),
        (True, "group", 42, 42, 0),
        (True, "private", 99, 42, 0),
        (True, "private", 42, 99, 0),
        (True, "private", 42, 0, 99),
    ],
)
async def test_callback_acknowledges_but_does_not_access_unauthorized_data(
    enabled, chat_type, user_id, owner, daily
):
    factory = Mock()
    query = SimpleNamespace(
        answer=AsyncMock(),
        data="v2fb:1:useful",
        from_user=SimpleNamespace(id=user_id),
        message=SimpleNamespace(chat=SimpleNamespace(id=42, type=chat_type), message_id=11),
    )
    settings = SimpleNamespace(
        v2_feedback_enabled=enabled,
        telegram_owner_user_id=owner,
        market_alert_chat_id=42,
        daily_research_report_chat_id=daily,
    )
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"settings": settings, "session_factory": factory})
    )
    await handle_feedback(SimpleNamespace(callback_query=query), context)
    query.answer.assert_awaited_once()
    factory.assert_not_called()


async def test_feedback_controls_attach_only_after_confirmed_delivery(monkeypatch):
    from telegram.error import TimedOut
    from test_alert_delivery import setup_dispatcher

    attach = AsyncMock()
    monkeypatch.setattr("news_agent.v2.feedback.attach_feedback", attach)
    dispatcher, repository, _ = setup_dispatcher()
    dispatcher.settings = dispatcher.settings.model_copy(update={"v2_feedback_enabled": True})
    assert await dispatcher.dispatch_once() == 1
    assert repository.item.status == "delivered"
    attach.assert_awaited_once()
    attach.reset_mock()
    dispatcher, repository, _ = setup_dispatcher(TimedOut())
    dispatcher.settings = dispatcher.settings.model_copy(update={"v2_feedback_enabled": True})
    assert await dispatcher.dispatch_once() == 0
    assert repository.item.status == "unknown"
    attach.assert_not_awaited()
