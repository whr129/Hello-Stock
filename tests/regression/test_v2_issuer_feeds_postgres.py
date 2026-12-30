"""Issuer collection against a disposable database, with every HTTP request replaced."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.error import HTTPError
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_alert_storage_postgres import URL, sessions  # noqa: F401
from test_market_alert_flow_postgres import flow  # noqa: F401

from news_agent.v2 import issuer_feeds
from news_agent.v2.eligibility import review_eligibility
from news_agent.v2.feed_catalog import ISSUER_FEEDS
from news_agent.v2.models import (
    EventEvidence,
    EventIssuer,
    EventRevision,
    MarketObservation,
    SourceCursor,
)
from news_agent.v2.projection import covered_issuers

pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.mark.parametrize("initial_age_hours", [1, 72, 73])
async def test_issuer_correction_after_freshness_window(
    sessions,  # noqa: F811
    monkeypatch,
    initial_age_hours,
):
    now = datetime.now(UTC)
    published = now - timedelta(hours=75)
    owner = SimpleNamespace(name="AMD", ticker="AMD", aliases=[], issuer_id=ISSUER_FEEDS["AMD"][2])

    async def members(session, cutoff):
        return [owner]

    monkeypatch.setattr("news_agent.v2.registry.capture_members", members)
    original = "Revenue increased by eleven percent."
    item = {
        "url": "https://ir.amd.com/news-events/press-releases/detail/111/" + uuid4().hex,
        "title": "Synthetic release",
        "text": original,
        "published_at": published,
    }
    batch = {"items": [item], "sampled_pages": 1, "page_errors": 0}
    monkeypatch.setattr(issuer_feeds, "fetch_releases", lambda *a, **k: batch)
    async with sessions() as session:
        await issuer_feeds.collect_issuer_feeds(
            session, tickers=["AMD"], now=published + timedelta(hours=initial_age_hours)
        )
        item["text"] = "Correction: revenue decreased by thirty percent."
        for _ in range(2):
            await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        source = await issuer_feeds.issuer_source(session, "AMD")
        first, corrected = await session.scalars(
            select(MarketObservation)
            .where(MarketObservation.url == item["url"])
            .order_by(MarketObservation.revision)
        )
        assert (first.excerpt, corrected.excerpt) == (original, item["text"])
        assert corrected.revision == 2 and corrected.observed_at == now
        assert corrected.published_at == published and not corrected.eligible
        events = list(
            await session.scalars(
                select(EventRevision)
                .join(EventEvidence)
                .where(EventEvidence.observation_id == corrected.id)
            )
        )
        if initial_age_hours > 72:
            assert first.metadata_json["historical_partial"]
            assert corrected.metadata_json["historical_partial"] and not events
        else:
            (event,) = events
            assert event.revision == 2 and event.payload["change"] == "corrected"
            assert not corrected.metadata_json["historical_partial"]
            eligibility = review_eligibility(
                source,
                corrected,
                member_issuer_ids={owner.issuer_id},
                direct_issuer_ids={owner.issuer_id},
                now=now,
            )
            assert not eligibility.eligible and eligibility.reason == "stale_issuer_release"


async def test_skipped_dated_release_blocks_coverage_until_clean_poll(
    sessions,  # noqa: F811
    monkeypatch,
):
    now = datetime(2026, 1, 5, 17, tzinfo=UTC)
    feed = b"""<rss version="2.0"><channel><title>Test</title>
    <item><title>Newest announcement</title>
    <link>https://ir.amd.com/news-events/press-releases/detail/112/new</link>
    <pubDate>Mon, 05 Jan 2026 16:00:00 GMT</pubDate></item>
    <item><title>Older announcement</title>
    <link>https://ir.amd.com/news-events/press-releases/detail/111/old</link>
    <pubDate>Mon, 05 Jan 2026 14:00:00 GMT</pubDate>
    <description>Synthetic details for the older announcement.</description></item>
    </channel></rss>"""
    url, _, issuer = ISSUER_FEEDS["AMD"]
    page = b"<html><p>No usable release text</p></html>"
    monkeypatch.setattr(
        issuer_feeds, "_fetch", lambda client, target, limit: feed if target == url else page
    )
    member = SimpleNamespace(issuer_id=issuer, ticker="AMD", aliases=[])
    async with sessions() as session:
        counts = await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        source = await issuer_feeds.issuer_source(session, "AMD")
        assert counts["AMD"]["observations_processed"] == counts["AMD"]["missed_releases"] == 1
        assert counts["AMD"]["skipped"] == {"missing_text": 1}
        assert source.last_success_at == now and source.last_error
        assert not covered_issuers([source], [member], now, now)
        watermark = f"capture:source:{source.id}"
        assert await session.get(SourceCursor, watermark) is None

        page = (
            b'<article class="full-news-article"><p>Recovered AMD earnings summary.</p></article>'
        )
        retry = now + timedelta(hours=1)
        counts = await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=retry)
        assert counts["AMD"]["observations_processed"] == 2
        assert counts["AMD"]["missed_releases"] == 0 and not source.last_error
        assert [event["error"] for event in source.poll_health["events"]] == [
            "incomplete_evidence", None,
        ]
        assert covered_issuers([source], [member], retry, now) == {issuer}
        assert await session.get(SourceCursor, watermark)

        def throttle(client, target, limit):
            if target == url:
                return feed
            raise HTTPError(target, 429, "private detail", {"Retry-After": "3600"}, None)

        monkeypatch.setattr(issuer_feeds, "_fetch", throttle)
        counts = await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=retry)
        assert counts["AMD"]["page_errors"] == 1
        assert source.poll_health["error"] == "http_429"
        assert "private" not in str(source.poll_health)
        result = await issuer_feeds.collect_issuer_feeds(
            session, tickers=["AMD"], now=retry + timedelta(minutes=30)
        )
        assert result["AMD"] == {"waiting": 1}


@pytest.mark.asyncio
async def test_issuer_collection_idempotency_owner_history_and_source_health(sessions, monkeypatch):  # noqa: F811
    now = datetime.now(UTC)
    owner = SimpleNamespace(name="AMD", ticker="AMD", aliases=[], issuer_id=ISSUER_FEEDS["AMD"][2])
    other = SimpleNamespace(name="Other Company", ticker="OTHER", aliases=[], issuer_id="other")

    async def members(session, cutoff):
        return [owner, other]

    monkeypatch.setattr("news_agent.v2.registry.capture_members", members)
    title = "AMD reports revenue alongside Other Company $OTHER " + uuid4().hex
    item = {
        "url": "https://ir.amd.com/news-events/press-releases/detail/111/" + uuid4().hex,
        "title": title,
        "text": "Revenue increased by ten percent this quarter.",
        "published_at": now - timedelta(hours=1),
    }
    batch = {"items": [item], "sampled_pages": 1, "page_errors": 0}
    monkeypatch.setattr(issuer_feeds, "fetch_releases", lambda *a, **k: batch)
    async with sessions() as session:
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        observations = list(
            await session.scalars(
                select(MarketObservation).where(
                    MarketObservation.url == item["url"],
                )
            )
        )
        assert len(observations) == 1
        assert observations[0].article_id is not None and observations[0].embedding is None
        links = list(
            await session.scalars(
                select(EventIssuer).where(
                    EventIssuer.observation_id == observations[0].id,
                )
            )
        )
        assert [link.issuer_id for link in links] == [owner.issuer_id]
        item["text"] = "Corrected revenue increased by eleven percent this quarter."
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        assert (
            await session.scalar(
                select(func.count())
                .select_from(MarketObservation)
                .where(
                    MarketObservation.url == item["url"],
                )
            )
            == 2
        )
        assert observations[0].excerpt == "Revenue increased by ten percent this quarter."
        item["url"] += "-old"
        item["published_at"] = now - timedelta(days=90)
        batch["page_errors"] = 1
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        old = await session.scalar(
            select(MarketObservation).where(
                MarketObservation.url == item["url"],
            )
        )
        assert old.metadata_json["historical_partial"] is True
        assert old.article_id is None
        assert not list(
            await session.scalars(
                select(EventEvidence).where(
                    EventEvidence.observation_id == old.id,
                )
            )
        )
        source = await issuer_feeds.issuer_source(session, "AMD")
        assert source.config["alert_enabled"] is False
        assert source.last_success_at == now and source.last_error
        await session.rollback()


@pytest.mark.asyncio
async def test_pre_roster_release_cannot_gain_attribution_after_activation(sessions, monkeypatch):  # noqa: F811
    now = datetime.now(UTC)
    active_at = now + timedelta(minutes=1)
    owner = SimpleNamespace(name="AMD", ticker="AMD", aliases=[], issuer_id=ISSUER_FEEDS["AMD"][2])

    async def members(session, cutoff):
        return [owner] if cutoff >= active_at else []

    monkeypatch.setattr("news_agent.v2.registry.capture_members", members)
    item = {
        "url": "https://ir.amd.com/news-events/press-releases/detail/111/" + uuid4().hex,
        "title": "AMD results " + uuid4().hex,
        "text": "Revenue increased by ten percent this quarter.",
        "published_at": now - timedelta(hours=1),
    }
    batch = {"items": [item], "sampled_pages": 0, "page_errors": 0}
    monkeypatch.setattr(issuer_feeds, "fetch_releases", lambda *a, **k: batch)
    async with sessions() as session:
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        session.info.pop("capture_members", None)
        item["text"] = "Corrected revenue increased by eleven percent this quarter."
        await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=active_at)
        ids = select(MarketObservation.id).where(MarketObservation.url == item["url"])
        assert not list(
            await session.scalars(
                select(EventIssuer).where(
                    EventIssuer.observation_id.in_(ids),
                )
            )
        )
        await session.rollback()


@pytest.mark.parametrize("revocation", [None, "source", "correction", "rewrite_correction"])
async def test_issuer_alerts_work_without_roster_membership(
    flow, monkeypatch, revocation,  # noqa: F811
):
    """A verified INTU release reaches Telegram without any evaluation roster."""
    from sqlalchemy import delete

    from news_agent.alerts.storage import MarketAlertDecision, MarketAlertDelivery, MarketAlertEvent
    from news_agent.storage.models import Article, Source

    async def no_members(session, cutoff):
        return []

    monkeypatch.setattr("news_agent.v2.registry.capture_members", no_members)
    feed, path, issuer_id = ISSUER_FEEDS["INTU"]
    item = {
        "url": "/".join(feed.split("/")[:3]) + path + "111/" + uuid4().hex,
        "title": "Intuit cuts annual revenue guidance after factory closure",
        "text": "INTU cuts its revenue forecast by 40% after a factory closure.",
        "published_at": flow.now,
    }
    batch = {"items": [item], "sampled_pages": 0, "page_errors": 0}
    monkeypatch.setattr(issuer_feeds, "fetch_releases", lambda *a, **k: batch)
    flow.settings.market_alert_strict_sources = True
    flow.service.settings.market_alert_strict_sources = True
    # Even a high-trust publisher outside the official set must not buy an assessment.
    await flow.service.process_once()
    flow.client.assess.assert_not_awaited()
    flow.client.assess.return_value = flow.judgment.model_copy(
        update={"sentiments": {"INTU": "negative"}}
    )
    async with flow.sessions.begin() as session:
        source = await session.scalar(select(Source).where(Source.url == flow.url))
        await session.execute(delete(Article).where(Article.source_id == source.id))
        source.url = source.external_account = feed
        source.provider = "issuer_rss"
        source.trust_score = 1.0
        source.config = {
            "research_enabled": True, "research_review_kind": "issuer_release",
            "issuer_ticker": "INTU", "issuer_id": issuer_id,
            "pipeline_tier": "v2_issuer", "alert_enabled": False,
        }
        await session.flush()
        await issuer_feeds.collect_issuer_feeds(session, tickers=["INTU"], now=flow.now)
        article = await session.scalar(select(Article).where(Article.url == item["url"]))
        observation = await session.get(
            MarketObservation, article.provider_metadata["observation_id"],
        )
        assert observation.article_id == article.id
        assert observation.article_revision == article.revision == 1
        assert not list(await session.scalars(
            select(EventIssuer).where(EventIssuer.observation_id == observation.id)
        ))
        # Repeated polls do not change captured evidence or article versions.
        await issuer_feeds.collect_issuer_feeds(session, tickers=["INTU"], now=flow.now)
        assert article.revision == 1 and observation.article_revision == 1
        check_time = max(datetime.now(UTC), article.created_at, article.updated_at)
    assert (await flow.service.process_once(now=check_time))["queued"] == 1
    assert flow.client.assess.await_count == 1
    await flow.service.process_once(now=check_time)
    assert flow.client.assess.await_count == 1
    if revocation in (None, "rewrite_correction"):
        # A differently worded release should keep both URLs but use one assessment.
        second = {
            **item, "url": item["url"] + "-second",
            "title": "Intuit lowers annual revenue outlook after factory closure",
            "text": "INTU reduces its revenue guidance by 40% after a factory closure.",
        }
        batch["items"] = [second]
        async with flow.sessions.begin() as session:
            await issuer_feeds.collect_issuer_feeds(session, tickers=["INTU"], now=check_time)
            other = await session.scalar(select(Article).where(Article.url == second["url"]))
            flow.service.started_at = other.updated_at
            check_time = max(check_time, other.updated_at)
        await flow.service.process_once(now=check_time)
        assert flow.client.assess.await_count == 1
        async with flow.sessions() as session:
            event = (await session.scalars(select(MarketAlertEvent))).one()
            assert event.revision == 1
            assert {e["url"] for e in event.evidence} == {item["url"], second["url"]}
        if revocation == "rewrite_correction":
            second["text"] = second["text"].replace("40%", "15%")
            async with flow.sessions.begin() as session:
                await issuer_feeds.collect_issuer_feeds(session, tickers=["INTU"], now=check_time)
            flow.client.assess.return_value = flow.judgment.model_copy(
                update={"delivery": "ignore", "reason_code": "routine_update"}
            )
            await flow.service.process_once(now=max(datetime.now(UTC), check_time))
            assert flow.client.assess.await_count == 2
            state = flow.client.assess.call_args.args[0]
            assert state["event_revision"] == 2
            assert [row["text"] for row in state["evidence"]] == [second["text"]]
            assert await flow.dispatcher.dispatch_once() == 0
            async with flow.sessions() as session:
                delivery = (await session.scalars(select(MarketAlertDelivery))).one()
                assert delivery.status == "expired"
            return
    if revocation:
        async with flow.sessions.begin() as session:
            source = await session.scalar(select(Source).where(Source.url == feed))
            if revocation == "source":
                source.config = source.config | {"research_enabled": False}
            else:
                item["title"] = "Withdrawn: Intuit cuts annual revenue guidance"
                await issuer_feeds.collect_issuer_feeds(
                    session, tickers=["INTU"], now=check_time,
                )
                article = await session.scalar(select(Article).where(Article.url == item["url"]))
                assert article.source_verified is False
                status = await session.scalar(
                    select(EventRevision.status)
                    .join(EventEvidence)
                    .join(MarketObservation)
                    .where(MarketObservation.url == item["url"], MarketObservation.revision == 2)
                )
                assert status == "withdrawn"
    assert await flow.dispatcher.dispatch_once() == (0 if revocation else 1)
    assert len(flow.sent) == (0 if revocation else 1)
    if not revocation:
        assert item["url"] in flow.sent[0]["text"]
        assert "INTU" in flow.sent[0]["text"]
    async with flow.sessions() as session:
        decisions = list(await session.scalars(select(MarketAlertDecision)))
        deliveries = list(await session.scalars(select(MarketAlertDelivery)))
        assert len(decisions) == len(deliveries) == 1
        assert decisions[0].status == "completed"
        assert deliveries[0].status == ("expired" if revocation else "delivered")


@pytest.mark.parametrize("gap", ["invalid_entry", "unexamined_entries"])
async def test_issuer_catchup_cursor_persists_without_claiming_complete_coverage(
    sessions, monkeypatch, gap,  # noqa: F811
):
    now = datetime.now(UTC)
    item = {
        "url": "https://ir.amd.com/news-events/press-releases/detail/111/" + uuid4().hex,
        "title": "Synthetic bounded capture",
        "text": "Quarterly revenue increased by ten percent.",
        "published_at": now,
    }
    calls = []
    batch = {
        "items": [item], "sampled_pages": 1, "page_errors": 0,
        "last_page_url": item["url"],
        "skipped": {gap: 1} if gap == "invalid_entry" else {},
        "unexamined_entries": int(gap == "unexamined_entries"),
    }

    def fetch(*args, **kwargs):
        calls.append(kwargs)
        return batch

    monkeypatch.setattr(issuer_feeds, "fetch_releases", fetch)
    async with sessions() as session:
        counts = await issuer_feeds.collect_issuer_feeds(session, tickers=["AMD"], now=now)
        source = await issuer_feeds.issuer_source(session, "AMD")
        assert counts["AMD"]["missed_releases"] == 1
        assert source.last_error == "incomplete_evidence"
        assert source.config["issuer_page_after"] == item["url"]
        assert source.config["alert_enabled"] is False
        assert await session.get(SourceCursor, f"capture:source:{source.id}") is None
        await session.flush()
        session.expire(source, ["config"])
        await session.refresh(source, ["config"])
        await issuer_feeds.collect_issuer_feeds(
            session, tickers=["AMD"], now=now + timedelta(hours=1),
        )
        assert calls[-1]["page_after"] == item["url"]
        assert item["url"] in calls[-1]["known_urls"]
        await session.rollback()


async def test_page_budget_progress_does_not_back_off_or_claim_unchecked_pages(
    sessions, monkeypatch,  # noqa: F811
):
    from news_agent.ingestion.polling import poll_interrupted, poll_paused

    now = datetime.now(UTC).replace(microsecond=0)
    ticker = "KLAC"
    feed_url, path, issuer = ISSUER_FEEDS[ticker]
    owner = SimpleNamespace(ticker=ticker, issuer_id=issuer, aliases=[])
    prefix = f"https://ir.kla.com{path}123/{uuid4().hex}-"
    entries = [
        dict(link=prefix + str(i), title="Results", published=now.isoformat(),
             published_parsed=now.utctimetuple(), summary="")
        for i in range(10)
    ]
    requested = []

    def fetch(client, url, size):
        if url == feed_url:
            return b"feed"
        requested.append(url)
        return b'<article class="full-news-article"><p>Our release about the quarter.</p></article>'

    monkeypatch.setattr(issuer_feeds, "_fetch", fetch)
    monkeypatch.setattr(issuer_feeds.feedparser, "parse", lambda _: SimpleNamespace(
        bozo=False, version="rss20", entries=entries,
    ))
    async with sessions() as session:
        source = await issuer_feeds.issuer_source(session, ticker)
        for cycle in range(5):
            # Exercise the slower schedule used when alerts are off.
            at = now + timedelta(minutes=cycle * 15)
            result = await issuer_feeds.collect_issuer_feeds(
                session, tickers=[ticker], limit=3, now=at,
            )
            assert result[ticker]["observations_processed"] == 3
            assert result[ticker]["missed_releases"] == 0
            assert result[ticker]["deferred_pages"] == 7
            assert not poll_interrupted(source) and not poll_paused(source, at)
            if len(set(requested)) < len(entries):
                assert not covered_issuers([source], [owner], at, now)
                assert await session.get(SourceCursor, f"capture:source:{source.id}") is None
            await session.flush()
            session.expire(source, ["config"])
            await session.refresh(source, ["config"])
        assert len(set(requested)) == len(entries)
        assert len(requested) == 15
        assert covered_issuers([source], [owner], at, now) == {issuer}
        cursor = await session.get(SourceCursor, f"capture:source:{source.id}")
        assert datetime.fromisoformat(cursor.cursor["last_success_at"]) == min(
            map(datetime.fromisoformat, source.config["issuer_page_checks"].values())
        )
        assert not covered_issuers([source], [owner], at, at)
        # A stale sweep cannot confer fresh coverage just because three pages were read.
        at += timedelta(hours=3)
        result = await issuer_feeds.collect_issuer_feeds(session, tickers=[ticker], limit=3, now=at)
        assert result[ticker]["pending_pages"] == 7
        assert not covered_issuers([source], [owner], at, now)
        await session.rollback()


async def test_collection_only_keeps_owner_evidence_out_of_alerts(sessions, monkeypatch):  # noqa: F811
    from news_agent.storage.models import Article
    from news_agent.v2.eligibility import alert_article_eligibility

    now = datetime.now(UTC)
    owner = SimpleNamespace(ticker="MSFT", aliases=[], issuer_id=ISSUER_FEEDS["MSFT"][2])
    url = f"https://news.microsoft.com/source/2026/12/01/{uuid4().hex}/"
    item = {
        "url": url, "title": "Microsoft announces earnings alongside $NVDA",
        "text": "Revenue increased by ten percent this quarter.", "published_at": now,
    }
    monkeypatch.setattr(
        issuer_feeds, "fetch_releases",
        lambda *args, **kw: {"items": [item], "sampled_pages": 1, "page_errors": 0},
    )

    async def members(session, cutoff):
        return [owner]

    monkeypatch.setattr("news_agent.v2.registry.capture_members", members)
    async with sessions() as session:
        for _ in range(2):
            await issuer_feeds.collect_issuer_feeds(session, tickers=["MSFT"], now=now)
        row = (await session.scalars(
            select(MarketObservation).where(MarketObservation.url == url)
        )).one()
        assert row.article_id is None
        assert (await session.scalars(
            select(EventIssuer.issuer_id).where(EventIssuer.observation_id == row.id)
        )).one() == owner.issuer_id
        assert await session.scalar(select(Article.id).where(Article.url == url)) is None
        source = await issuer_feeds.issuer_source(session, "MSFT")
        assert alert_article_eligibility(source, row, now).reason == "outside_alert_coverage"
