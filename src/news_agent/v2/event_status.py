"""Event revision states shared by capture and historical replay."""

from enum import StrEnum


class EventStatus(StrEnum):
    ACTIVE = "active"
    WITHDRAWN = "withdrawn"

    @classmethod
    def historical(cls, value: str) -> "EventStatus":
        # Retain the original spelling in exported audit records. Legacy corrected
        # rows supersede earlier evidence without providing an active replacement.
        if value in ("retracted", "corrected"):
            return cls.WITHDRAWN
        try:
            return cls(value)
        except ValueError as exc:
            raise ValueError("Unknown event status") from exc
