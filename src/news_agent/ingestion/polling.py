"""Persist source cooldowns and a bounded history of failed polls and recoveries."""

from datetime import datetime, timedelta
from random import uniform

from news_agent.storage.models import Source


def poll_time(value: object) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value))
        return stamp if stamp.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def poll_paused(source: Source, now: datetime) -> bool:
    retry_at = poll_time((getattr(source, "poll_health", None) or {}).get("retry_at"))
    return bool(retry_at and retry_at > now)


def poll_interrupted(source: Source) -> bool:
    state = getattr(source, "poll_health", None)
    if state is not None:
        return bool(state.get("error"))
    # Pre-migration sources have independent fast and bulk clocks.
    config = getattr(source, "config", None) or {}
    return bool(source.last_error or config.get("alert_last_error"))


def backoff(base: int, attempt: int, cap: int) -> float:
    delay = min(cap, max(0, base) * 2 ** min(attempt - 1, 10))
    return min(cap, uniform(delay, delay * 1.25))


def record_poll(
    source: Source,
    stage: str,
    at: datetime,
    *,
    duration_ms: int,
    error: str | None = None,
    retry_at: datetime | None = None,
) -> bool:
    """Record a poll under the source lock. Reject late results before updating legacy fields."""
    state = getattr(source, "poll_health", None) or {}
    events = state.get("events", [])
    if not error and not poll_interrupted(source):
        # A faster lane's routine success must not starve the other lane's own clock.
        if stage == "bulk" and source.last_fetched_at and source.last_fetched_at > at:
            return False
        return True
    if stage in {"fast", "bulk"}:
        # Ordinary successes are already timestamped. A bulk write may commit minutes later.
        latest = (
            poll_time((source.config or {}).get("alert_last_success_at")),
            getattr(source, "last_success_at", None),
            poll_time(events[-1]["at"]) if events else None,
        )
        if any(stamp and stamp > at for stamp in latest) or (not error and poll_paused(source, at)):
            return False
    failures = state.get("failures", 0) + 1
    review = False
    if error:
        # Leave room for a probe inside the 30-minute primary alert window.
        cap = 900 if (source.config or {}).get("research_enabled") is True else 3600
        if error in {"http_401", "http_403"}:
            review = state.get("error") in {"http_401", "http_403"}
            delay = cap if review else 300
        else:
            delay = backoff(60, failures, cap)
            if failures >= 3:
                delay = max(900, delay)
        retry_at = max(at + timedelta(seconds=delay), retry_at or at)
        retry_at = max(retry_at, poll_time(state.get("retry_at")) or at)
    event = {
        "at": at.isoformat(),
        "stage": stage,
        "duration_ms": duration_ms,
        "error": error,
        "retry_at": retry_at.isoformat() if retry_at else None,
    }
    current = {**event, "failures": failures, "review": review} if error else {}
    source.poll_health = {**current, "events": [*events[-31:], event]}
    return True
