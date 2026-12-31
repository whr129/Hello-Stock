from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from urllib.error import HTTPError

import httpx

from news_agent.ingestion.errors import error_code, retry_after
from news_agent.ingestion.polling import poll_paused, record_poll
from news_agent.storage.models import Source

NOW = datetime(2026, 12, 25, 14, tzinfo=UTC)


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
