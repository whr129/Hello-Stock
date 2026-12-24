from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from news_agent.ingestion.feeds import parse_feed
from news_agent.ingestion.pacing import host_interval, provider_host
from news_agent.v2.capture import event_key, public_url
from news_agent.v2.discovery import candidate_phrases, evidence_query, valid_embedding


@pytest.mark.parametrize(
    "date,expected",
    [
        ("2026-10-30T14:30:00+02:00", datetime(2026, 10, 30, 12, 30, tzinfo=UTC)),
        ("2026-10-30T12:30:00Z", datetime(2026, 10, 30, 12, 30, tzinfo=UTC)),
        ("invalid", None),
    ],
)
def test_atom_dates_are_utc_and_invalid_dates_stay_missing(monkeypatch, date, expected):
    payload = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
    <id>stable-id</id><title>Policy</title><link href="https://example.com/policy"/>
    <updated>{date}</updated></entry></feed>""".encode()

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return payload

    monkeypatch.setattr("news_agent.ingestion.feeds.urlopen", lambda *a, **k: Response())
    assert parse_feed("https://example.com/feed")[0].published_at == expected


def test_provider_limits_and_vector_rejection():
    source = SimpleNamespace(
        provider="rss", external_account=None, url="https://data.sec.gov/feed", config={}
    )
    assert provider_host(source) == "sec.gov"
    source.config = {"provider_min_interval_seconds": -1}
    assert host_interval(source) == 0.2
    source.config = {"provider_min_interval_seconds": "nan"}
    assert host_interval(source) == 1
    assert not valid_embedding([0.0] * 1536)
    assert not valid_embedding([float("nan")] * 1536)
    assert not valid_embedding([1.0] * 3)
    assert valid_embedding([1.0] * 1536)


def test_evidence_helpers_do_not_invent_company_relationships():
    assert "memory bandwidth" in candidate_phrases("New memory bandwidth technology")
    assert public_url("https://example.com/article?id=1")
    assert not public_url("https://user:password@example.com/article")
    assert event_key({}, "https://a.com/1", "title", "text") == event_key(
        {}, "https://b.com/2", "title", "text"
    )
    with pytest.raises(ValueError, match="timezone"):
        evidence_query(datetime(2026, 1, 1))


@pytest.mark.asyncio
async def test_capture_rejects_wrong_provider_dimension_before_legacy_padding():
    from unittest.mock import AsyncMock

    from news_agent.memory.embeddings import EmbeddingService

    service = EmbeddingService(SimpleNamespace(openai_api_key="", embedding_model="example"))
    result = SimpleNamespace(data=[SimpleNamespace(embedding=[1.0])])
    service.client = SimpleNamespace(
        embeddings=SimpleNamespace(create=AsyncMock(return_value=result))
    )
    assert await service.embed_text("test", exact_dimension=True) == []
    assert len(await service.embed_text("test")) == 1536
