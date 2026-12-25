"""Keep private research access separate from administrative authority."""

from typing import Any


def private_reader(settings: Any, chat: Any, user: Any) -> bool:
    return (
        chat.type == "private"
        and chat.id == user.id
        and chat.id > 0
        and chat.id
        in {
            getattr(settings, "telegram_owner_user_id", 0),
            getattr(settings, "daily_research_report_chat_id", 0),
            getattr(settings, "market_alert_chat_id", 0),
        }
    )


def contains_secret_field(text: str) -> bool:
    parts = text.lower().split()
    if len(parts) < 3 or parts[0].split("@", 1)[0] != "/sourceconfig":
        return False
    key = parts[2].replace("-", "").replace("_", "")
    return any(
        term in key for term in ("apikey", "token", "password", "secret", "authorization", "cookie")
    )
