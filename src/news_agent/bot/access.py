"""Keep private research access separate from administrative authority."""

from typing import Any


def private_target_allowed(settings: Any, chat_id: int, *, for_read: bool = False) -> bool:
    """Validate a proposed private target without inferring a delivery destination."""
    if chat_id <= 0:
        return False
    owner = getattr(settings, "telegram_owner_user_id", 0)
    if owner:
        return chat_id == owner

    # Legacy installations may have one recipient but no explicit owner.
    daily = getattr(settings, "daily_research_report_chat_id", 0)
    market = getattr(settings, "market_alert_chat_id", 0)
    runtime = getattr(settings, "runtime_alert_telegram_chat_id", 0)
    if for_read and chat_id not in (daily, market):
        return False  # Runtime notifications alone never grant research access.
    return {target for target in (daily, market, runtime) if target > 0} == {chat_id}


def private_reader(settings: Any, chat: Any, user: Any) -> bool:
    return (
        chat.type == "private"
        and chat.id == user.id
        and private_target_allowed(settings, chat.id, for_read=True)
    )


def contains_secret_field(text: str) -> bool:
    parts = text.lower().split()
    if len(parts) < 3 or parts[0].split("@", 1)[0] != "/sourceconfig":
        return False
    key = parts[2].replace("-", "").replace("_", "")
    return any(
        term in key for term in ("apikey", "token", "password", "secret", "authorization", "cookie")
    )
