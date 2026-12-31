from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError

import httpx


class ConflictingFeedEntries(ValueError):
    pass


def _http_error(error: BaseException | None) -> HTTPError | httpx.HTTPStatusError | None:
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, (HTTPError, httpx.HTTPStatusError)):
            return error
        error = error.__cause__
    return None


def http_error_status(error: BaseException) -> int | None:
    """Read structured status codes without interpreting remote error text."""
    exc = _http_error(error)
    if isinstance(exc, HTTPError):
        return exc.code
    return exc.response.status_code if exc else None


def error_code(error: BaseException) -> str:
    status = http_error_status(error)
    if status is not None:
        return f"http_{status}"
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(error, (URLError, ConnectionError, OSError, httpx.TransportError)):
        return "network"
    if isinstance(error, ConflictingFeedEntries):
        return "conflicting_entries"
    if isinstance(error, ValueError):
        return "invalid_feed"
    return "provider_failed"


def retry_after(error: BaseException, now: datetime) -> datetime | None:
    """Accept delay seconds or an HTTP date. Never persist provider headers."""
    exc = _http_error(error)
    if exc is None:
        return None
    headers = exc.headers if isinstance(exc, HTTPError) else exc.response.headers
    value = (headers or {}).get("Retry-After", "").strip()
    if not value or len(value) > 128:
        return None
    try:
        if value.isascii() and value.isdecimal():
            stamp = now + timedelta(seconds=int(value))
        else:
            stamp = parsedate_to_datetime(value)
            if stamp.tzinfo is None:
                return None
            stamp = stamp.astimezone(UTC)
        return stamp if stamp > now else None
    except (TypeError, ValueError, OverflowError):
        return None
