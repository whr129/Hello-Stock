"""Private, authenticated usefulness feedback for confirmed alert deliveries."""

import logging
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, mapped_column
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from news_agent.alerts.storage import MarketAlertDelivery
from news_agent.storage.models import Base

logger = logging.getLogger(__name__)
RATINGS = {"useful": "Useful", "already_knew": "Already knew", "irrelevant": "Irrelevant"}


class AlertFeedback(Base):
    __tablename__ = "alert_feedback"
    __table_args__ = (
        CheckConstraint("rating IN ('useful', 'already_knew', 'irrelevant')"),
        CheckConstraint("chat_id = telegram_user_id AND chat_id > 0"),
    )
    delivery_id: Mapped[int] = mapped_column(
        ForeignKey("market_alert_deliveries.id", ondelete="CASCADE"), primary_key=True
    )
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int] = mapped_column(Integer)
    rating: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def verified_delivery(
    delivery, *, user_id: int, chat_id: int, message_id: int, chat_type: str
) -> bool:
    return bool(
        delivery is not None
        and chat_type == "private"
        and chat_id > 0
        and user_id == chat_id == delivery.destination
        and delivery.status == "delivered"
        and message_id in delivery.message_ids
    )


async def record_feedback(
    session,
    *,
    delivery_id: int,
    user_id: int,
    chat_id: int,
    message_id: int,
    chat_type: str,
    rating: str,
) -> str:
    if rating not in RATINGS:
        return "invalid"
    delivery = await session.get(MarketAlertDelivery, delivery_id, with_for_update=True)
    if not verified_delivery(
        delivery, user_id=user_id, chat_id=chat_id, message_id=message_id, chat_type=chat_type
    ):
        return "unavailable"
    result = await session.execute(
        insert(AlertFeedback)
        .values(
            delivery_id=delivery_id,
            telegram_user_id=user_id,
            chat_id=chat_id,
            message_id=message_id,
            rating=rating,
        )
        .on_conflict_do_nothing(index_elements=["delivery_id", "telegram_user_id"])
        .returning(AlertFeedback.delivery_id)
    )
    return "saved" if result.scalar_one_or_none() is not None else "already_saved"


async def attach_feedback(bot, factory, delivery_id: int) -> None:
    """Best effort UI update after confirmed delivery, never alters its delivery state."""
    try:
        async with factory() as session:
            delivery = await session.get(MarketAlertDelivery, delivery_id)
            if not delivery or delivery.status != "delivered" or delivery.destination <= 0:
                return
            destination, message_ids = delivery.destination, list(delivery.message_ids)
        chat = await bot.get_chat(destination)
        if chat.type != "private" or chat.id != destination:
            return
        markup = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(label, callback_data=f"v2fb:{delivery_id}:{rating}")
                    for rating, label in RATINGS.items()
                ]
            ]
        )
        for message_id in message_ids:
            await bot.edit_message_reply_markup(
                chat_id=destination, message_id=message_id, reply_markup=markup
            )
    except Exception:
        # Delivery is already committed. Missing controls are preferable to replaying a send.
        logger.warning("Could not attach feedback controls to confirmed alert", exc_info=False)


async def handle_feedback(update, context) -> None:
    query = update.callback_query
    if query is None:
        return
    await query.answer()
    data = context.application.bot_data
    settings = data.get("settings")
    if not settings or not getattr(settings, "v2_feedback_enabled", False):
        return
    message, user = query.message, query.from_user
    if message is None or user is None or not isinstance(query.data, str):
        return
    parts = query.data.split(":")
    if len(parts) != 3 or parts[0] != "v2fb" or not parts[1].isascii() or not parts[1].isdigit():
        return
    if len(parts[1]) > 10 or not 0 < int(parts[1]) <= 2147483647 or parts[2] not in RATINGS:
        return
    allowed = {
        getattr(settings, "market_alert_chat_id", 0),
        getattr(settings, "daily_research_report_chat_id", 0),
    } - {0}
    if (
        message.chat.type != "private"
        or message.chat.id != user.id
        or message.chat.id not in allowed
    ):
        return
    factory = data["session_factory"]
    async with factory() as session:
        status = await record_feedback(
            session,
            delivery_id=int(parts[1]),
            user_id=user.id,
            chat_id=message.chat.id,
            message_id=message.message_id,
            chat_type=message.chat.type,
            rating=parts[2],
        )
        await session.commit()
    if status in {"saved", "already_saved"}:
        await message.reply_text(
            "Feedback saved privately."
            if status == "saved"
            else "Feedback was already recorded for this alert."
        )
