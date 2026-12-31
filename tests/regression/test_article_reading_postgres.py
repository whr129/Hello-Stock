"""A reported event needs an active headline, publisher grant and exact evidence."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401
from test_v2_headlines_postgres import restore_registry  # noqa: F401

from news_agent.discovery.models import reservations
from news_agent.ingestion import pacing, publisher
from news_agent.settings import Settings
from news_agent.v2 import article_reading as worker
from news_agent.v2 import headlines
from news_agent.v2.models import ArticleReading, EventEvidence, MarketObservation, SourceCursor

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")

TITLE = "Orion reports record quarterly earnings and raises guidance"
PARAGRAPHS = (
    "Orion reported Q3 revenue of $5 billion in its quarterly financial results.",
    "Orion raised its annual earnings guidance to $5 per share after the latest results.",
    "The company provided more information about its quarterly activities. " * 6,
)


@pytest_asyncio.fixture
async def lead(sessions, monkeypatch):  # noqa: F811
    now = datetime.now(UTC) - timedelta(minutes=35)
    tag = uuid4().hex
    url = f"https://example.org/news/{tag}"
    async with sessions.begin() as session:
        registry = await headlines.configure_scope(
            session, {"members": [dict(issuer_id=tag, ticker="OCOR", name="Orion")]}
        )
        old = set(await session.scalars(select(reservations.c.id)))
    monkeypatch.setattr(headlines, "fetch_headlines", lambda: (now, [dict(title=TITLE, link=url)]))
    monkeypatch.setattr(worker, "reserve_host", AsyncMock())
    monkeypatch.setattr(worker, "send_request", AsyncMock(side_effect=AssertionError))
    assert (await headlines.collect_headlines(sessions, now=now))["saved"] == 1
    async with sessions() as session:
        row = await session.scalar(select(MarketObservation).where(MarketObservation.url == url))
        assert row.metadata_json["opening"]["selected"]
    policy = dict(
        publisher="Fixture", host="example.org", path="/news/", source="fixture-release",
        rights_ref="test-grant", valid_from=(now - timedelta(days=1)).isoformat(),
        expires=(now + timedelta(days=1)).isoformat(), uses=["fetch", "store", "quote"],
        quote_limit=100,
    )
    settings = Settings(_env_file=None, change_capture_enabled=True, openai_api_key="fixture")
    launch = dict(
        approved=True, database="news_agent_alert_tests", scope_id=registry["scope_id"],
        publishers=[policy],
    )
    settings.article_reading_launch_json = json.dumps(launch)
    try:
        yield row, settings, launch
    finally:
        async with sessions.begin() as session:
            await session.execute(delete(MarketObservation).where(MarketObservation.url == url))
            await session.execute(delete(reservations).where(
                reservations.c.purpose == "extraction", reservations.c.id.not_in(old),
                reservations.c.ledger.startswith("provider:production:"),
            ))


async def test_selected_page_to_citations_and_correction(sessions, lead, monkeypatch):  # noqa: F811
    row, settings, launch = lead
    calls = []
    async with sessions.begin() as session:
        stored = await session.get(MarketObservation, row.id)
        opening = dict(stored.metadata_json["opening"], method="decisions", probability=0.92)
        stored.metadata_json = {**stored.metadata_json, "opening": opening}

    def serve(host, target, limit):
        calls.append(target)
        assert host == "example.org"
        if target == "/robots.txt":
            return 200, "text/plain", b"User-agent: *\nCrawl-delay: 7", "utf-8"
        html = (
            f'<title>{TITLE}</title><meta property="article:published_time" '
            f'content="{row.observed_at.isoformat()}"><article>'
            + "".join(f"<p>{p}</p>" for p in PARAGRAPHS) + "</article>"
        )
        return 200, "text/html", html.encode(), "utf-8"

    monkeypatch.setattr(publisher, "get", serve)
    monkeypatch.setattr(publisher, "sleep", AsyncMock())
    runs = await asyncio.gather(*(worker.read_cycle(sessions, settings) for _ in range(2)))
    assert sum(run["events"] for run in runs) == 2
    assert len(calls) == 2 and calls[0] == "/robots.txt"
    assert [
        call.args[1].config["provider_min_interval_seconds"]
        for call in worker.reserve_host.await_args_list
    ] == [1, 7]
    assert (await worker.read_cycle(sessions, settings))["attempted"] == 0
    worker.send_request.assert_not_called()
    async with sessions() as session:
        item, = await worker.recent_events(session, settings)
        assert item["url"] == row.url and item["status"] == "reported_unverified"
        assert [e["action"] for e in item["events"]] == ["earnings", "guidance"]
        assert item["events"][1]["change"] == "raised"
        assert item["quotes"] == {1: PARAGRAPHS[0]}
        assert not await session.scalar(
            select(EventEvidence).where(EventEvidence.observation_id == row.id)
        )
        headline = await session.get(MarketObservation, row.id)
        assert not headline.eligible and not headline.article_id and not headline.excerpt
        settings.article_reading_launch_json = json.dumps(dict(launch, approved=False))
        assert await worker.recent_events(session, settings) == []
        settings.article_reading_launch_json = json.dumps(launch)
    now = datetime.now(UTC)
    monkeypatch.setattr(headlines, "fetch_headlines", lambda: (
        now, [dict(title="Orion corrects earnings guidance", link=row.url)]
    ))
    assert (await headlines.collect_headlines(sessions, now=now))["saved"] == 1
    async with sessions() as session:
        assert await worker.recent_events(session, settings) == []
        assert (await session.get(ArticleReading, row.id)).status == "candidate"


async def test_two_article_urls_share_one_publisher_clock(sessions, monkeypatch):  # noqa: F811
    host = f"{uuid4().hex}.example.org"
    monkeypatch.setattr(pacing, "asyncio", SimpleNamespace(sleep=AsyncMock()))
    before = datetime.now(UTC)
    try:
        await asyncio.gather(*(
            pacing.reserve_host(sessions, SimpleNamespace(
                provider="rss", external_account=f"https://{host}/news/{i}",
                config={"provider_min_interval_seconds": 7},
            )) for i in range(2)
        ))
        async with sessions() as session:
            cursor = await session.get(SourceCursor, "rate:" + host)
            next_at = datetime.fromisoformat(cursor.cursor["next_at"])
            assert next_at >= before + timedelta(seconds=14)
    finally:
        async with sessions.begin() as session:
            await session.execute(
                delete(SourceCursor).where(SourceCursor.source_identity == "rate:" + host)
            )


async def test_no_early_or_unpermitted_fetch(sessions, lead, monkeypatch):  # noqa: F811
    row, settings, launch = lead
    fetch = AsyncMock(side_effect=AssertionError)
    monkeypatch.setattr(worker, "download", fetch)
    policy = launch["publishers"][0]
    for change in (
        {"approved": False}, {"database": "different"}, {"scope_id": "wrong"},
        {"publishers": [dict(policy, path="/private/")]},
        {"publishers": [dict(policy, uses=["fetch"])]},
        {"publishers": [dict(policy, expires=row.observed_at.isoformat())]},
        {"publishers": [policy, policy]},
    ):
        settings.article_reading_launch_json = json.dumps(launch | change)
        assert not (await worker.read_cycle(sessions, settings)).get("attempted")
    settings.article_reading_launch_json = json.dumps(launch)
    settings.headline_review_launch_json = "pending"
    assert (await worker.read_cycle(sessions, settings))["attempted"] == 0
    async with sessions.begin() as session:
        stored = await session.get(MarketObservation, row.id)
        opening = dict(stored.metadata_json["opening"], method="decisions", probability=0.01)
        stored.metadata_json = {**stored.metadata_json, "opening": opening}
    assert (await worker.read_cycle(sessions, settings))["attempted"] == 0
    fetch.assert_not_called()


async def test_withdrawal_during_download_discards_body(sessions, lead, monkeypatch):  # noqa: F811
    row, settings, _ = lead

    async def withdraw(*args, **kwargs):
        async with sessions.begin() as session:
            stored = await session.get(MarketObservation, row.id)
            stored.metadata_json = {**stored.metadata_json, "withdrawn": True}
        return publisher.Download(PARAGRAPHS, row.observed_at)

    monkeypatch.setattr(worker, "download", withdraw)
    assert (await worker.read_cycle(sessions, settings))["stale"] == 1
    async with sessions() as session:
        assert not (await session.get(ArticleReading, row.id)).receipt
        assert await worker.recent_events(session, settings) == []


async def test_withdrawn_while_paced_stops_before_page(sessions, lead, monkeypatch):  # noqa: F811
    row, settings, _ = lead

    async def wait_for_slot(factory, source):
        if source.config["provider_min_interval_seconds"] == 5:
            async with factory.begin() as session:
                stored = await session.get(MarketObservation, row.id)
                stored.metadata_json = {**stored.metadata_json, "withdrawn": True}

    calls = []

    def serve(host, target, limit):
        calls.append(target)
        return 200, "text/plain", b"User-agent: *\nCrawl-delay: 5", "utf-8"

    monkeypatch.setattr(worker, "reserve_host", wait_for_slot)
    monkeypatch.setattr(publisher, "sleep", AsyncMock())
    monkeypatch.setattr(publisher, "get", serve)
    assert (await worker.read_cycle(sessions, settings))["stale"] == 1
    assert calls == ["/robots.txt"]


@pytest.mark.parametrize("code,failed", [("network", 1), ("robots_excluded", 0)])
async def test_failures_distinct_from_denials(
    sessions, lead, monkeypatch, code, failed  # noqa: F811
):
    row, settings, _ = lead
    monkeypatch.setattr(worker, "download", AsyncMock(side_effect=publisher.DownloadError(code)))
    assert await worker.read_cycle(sessions, settings) == {
        "attempted": 1, "events": 0, "failed": failed, code: 1,
    }
    async with sessions() as session:
        assert not (await session.get(ArticleReading, row.id)).receipt


@pytest.mark.parametrize("outcome", [
    "accepted", "refused", "no_rights", "limit", "unknown", "proposal", "uncertain",
])
async def test_optional_primary_selection_shares_budget(
    sessions, lead, monkeypatch, outcome  # noqa: F811
):
    row, settings, launch = lead
    if outcome != "no_rights":
        launch["publishers"][0]["uses"].append("model")
    launch["decisions"] = dict(
        approved=True, monthly_usd=0.000001 if outcome == "limit" else 5,
        pricing_expires=(datetime.now(UTC) + timedelta(days=1)).isoformat(),
    )
    settings.article_reading_launch_json = json.dumps(launch)
    proposal = outcome in {"proposal", "uncertain"}
    paragraphs = ("Orion was awarded a supply contract.",) if proposal else PARAGRAPHS
    monkeypatch.setattr(worker, "download", AsyncMock(
        return_value=publisher.Download(paragraphs, row.observed_at)
    ))
    requests = []

    async def respond(key, packet):
        requests.append(packet)
        if outcome == "unknown":
            raise TimeoutError("secret")
        data = json.loads(packet.body["input"])
        assert "https://" not in packet.body["input"]
        answers = []
        for q in packet.body["questions"]:
            a = dict(name=q["name"], type=q["type"])
            if q["type"] == "choice":
                action, evidence = ("order", "p1") if proposal else ("guidance", "p2")
                a["choice"] = action if q["name"] == "action" else evidence
            elif q["name"] == "claim0":
                assert data["claims"]["claim0"] == {
                    "action": "order", "companies": ["Orion"], "paragraphs": [1],
                }
                a["probability"] = 0.84 if outcome == "uncertain" else 0.95
            else:
                name = data["candidates"][int(q["name"][1:])]
                a["probability"] = float(name == "Orion")
            answers.append(a)
        if outcome == "refused":
            answers[0] = dict(name="action", type="refusal")
        return json.dumps(dict(
            model=packet.body["model"], answers=answers,
            usage=dict(input_tokens=300, output_tokens=0)
        )).encode()

    monkeypatch.setattr(worker, "send_request", respond)
    run = await worker.read_cycle(sessions, settings)
    assert run["events"] == (int(outcome == "proposal") if proposal else 2)
    assert run["failed"] == int(outcome in ("unknown", "refused"))
    assert (await worker.read_cycle(sessions, settings))["attempted"] == 0
    assert len(requests) == int(outcome not in {"no_rights", "limit"})
    async with sessions() as session:
        receipt = (await session.get(ArticleReading, row.id)).receipt
        if proposal:
            if outcome == "uncertain":
                assert receipt["events"] == [] and receipt["model_result"] == "abstained"
            else:
                assert receipt["method"] == "decisions_proposal"
                cited, = await worker.recent_events(session, settings)
                assert cited["events"][0]["action"] == "order"
                assert cited["quotes"] == {1: paragraphs[0]}
                assert not await worker.recent_events(session, settings, grouped=True)
            return
        first = "guidance" if outcome == "accepted" else "earnings"
        assert receipt["events"][0]["action"] == first
        assert run["model_" + receipt["model_result"]] == 1
        assert "secret" not in str(receipt)
        assert receipt["model_result"] == {
            "accepted": "settled", "refused": "invalid_response", "limit": "limit",
            "unknown": "unknown", "no_rights": "denied",
        }[outcome]
        if requests:
            usage = (await session.execute(select(reservations).where(
                reservations.c.purpose == "extraction",
                reservations.c.ledger.startswith("provider:production:"),
            ))).mappings().one()
            if outcome == "unknown":
                assert usage["status"] == "unknown"
            else:
                assert usage["actual"] == Decimal("0.00003")
