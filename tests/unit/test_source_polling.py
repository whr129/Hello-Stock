from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from urllib.error import HTTPError

import httpx
import pytest

from news_agent.graph.nodes import SchedulerNodes, _source_health_suppressed, _source_is_due
from news_agent.ingestion.errors import error_code, retry_after
from news_agent.ingestion.polling import poll_paused, record_poll
from news_agent.settings import Settings
from news_agent.storage.models import Source

NOW = datetime(2026, 12, 25, 14, tzinfo=UTC)


@pytest.mark.parametrize(("research", "minutes"), [(False, 60), (True, 15)])
def test_source_pause_expires_even_when_quality_would_prevent_recovery(research, minutes):
    source = Source(provider="rss", config={"research_enabled": research}, enabled=True)
    settings = Settings(_env_file=None, source_health_min_score=99)
    record_poll(source, "fast", NOW, duration_ms=42, error="http_403")
    assert not _source_is_due(source, settings, NOW + timedelta(minutes=1))
    assert not source.poll_health["review"]
    later = NOW + timedelta(minutes=5)
    assert _source_is_due(source, settings, later)
    record_poll(source, "bulk", later, duration_ms=20, error="http_403")
    assert source.enabled and source.poll_health["review"]
    check = later + timedelta(minutes=minutes)
    assert poll_paused(source, check - timedelta(seconds=1))
    assert _source_is_due(source, settings, check)
    assert not _source_health_suppressed(source, settings)
    record_poll(source, "fast", check, duration_ms=11)
    record_poll(source, "fast", check + timedelta(hours=1), duration_ms=11)
    assert not poll_paused(source, check)
    assert set(source.poll_health) == {"events"}
    assert [e["error"] for e in source.poll_health["events"]] == ["http_403", "http_403", None]


def test_retry_after_respects_server_date_and_rejects_untrusted_text():
    due = NOW + timedelta(hours=4)
    for header in ("14400", format_datetime(due, usegmt=True)):
        error = HTTPError("https://private.invalid", 429, "secret", {"Retry-After": header}, None)
        wrapped = ValueError("internal")
        wrapped.__cause__ = error
        assert error_code(wrapped) == "http_429"
        assert retry_after(wrapped, NOW) == due
        source = Source()
        record_poll(source, "fast", NOW, duration_ms=8, error=error_code(error), retry_at=due)
        assert poll_paused(source, due - timedelta(seconds=1))
        assert not poll_paused(source, due)
        assert "secret" not in str(source.poll_health)
    for bogus in ("-1", "9" * 5000, "never", "Tue, 15 Nov 1994 08:12:31 GMT"):
        exc = httpx.HTTPStatusError(
            "secret", request=httpx.Request("GET", "https://private.invalid"),
            response=httpx.Response(503, headers={"Retry-After": bogus}),
        )
        assert retry_after(exc, NOW) is None


def test_poll_history_is_bounded_and_normal_success_does_not_write():
    source = Source()
    record_poll(source, "fast", NOW, duration_ms=1)
    assert source.poll_health is None
    for index in range(36):
        stamp = NOW + timedelta(hours=2 * index)
        record_poll(source, "fast", stamp, duration_ms=2, error="timeout")
        delay = (datetime.fromisoformat(source.poll_health["retry_at"]) - stamp).total_seconds()
        if index < 2:
            assert 60 * 2**index <= delay <= 75 * 2**index
        else:
            assert 900 <= delay <= 3600
    assert len(source.poll_health["events"]) == 32
    assert source.poll_health["failures"] == 36


@pytest.mark.parametrize("status", [403, 429, 503])
async def test_bulk_does_not_repeat_denials_or_sleep_on_retry_after(status):
    attempts = []
    error = HTTPError("https://private.invalid/token", status, "secret", {}, None)
    if status != 403:
        error.headers["Retry-After"] = "3200"

    def fail():
        raise error

    node = SchedulerNodes.__new__(SchedulerNodes)
    with pytest.raises(HTTPError):
        await node._run_with_retries(
            label="source", func=fail, timeout_seconds=2, attempts=attempts,
            max_attempts=3, backoff_seconds=0, source_request=True,
        )
    assert len(attempts) == 1
    assert attempts[0]["error"] == f"http_{status}"
    assert "secret" not in str(attempts)
