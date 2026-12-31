"""Public V2 history is never a substitute for an independently labelled archive."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from psycopg.rows import dict_row
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from test_alert_storage_postgres import URL, safe_url

from news_agent.evaluation.discovery import v2_history
from news_agent.storage.models import Source
from news_agent.v2.feed_catalog import ISSUER_FEEDS, NEWSROOMS, issuer_release_url
from news_agent.v2.models import MarketObservation

FEED, PREFIX, ISSUER = ISSUER_FEEDS["AMD"]
RELEASE = "https://ir.amd.com" + PREFIX + "123/fictional"
DAY = datetime(2025, 1, 2, tzinfo=UTC)
pytestmark = pytest.mark.skipif(not URL, reason="Dedicated PostgreSQL test URL required")


@pytest.fixture
def conn(tmp_path):
    policy = dict(
        source="fixture",
        issuer=ISSUER,
        host="ir.amd.com",
        path=PREFIX,
        valid_from="2024-01-01T00:00:00Z",
        expires="2099-01-01T00:00:00Z",
        rights_ref="fictional",
        publisher="mock",
        quote_limit=250,
        uses=["fetch", "store", "index", "quote"],
    )
    manifest = dict(
        dataset="development",
        policies=[policy],
        reviewed_at="2025-02-01T00:00:00Z",
        cutoffs=["2025-01-02T01:00:00Z", "2025-01-04T01:00:00Z"],
    )
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    engine = create_engine(make_url(safe_url()).set(drivername="postgresql+psycopg"))
    try:
        with engine.connect() as c:
            for table in ("sources", "market_observations"):
                c.execute(
                    text(f"CREATE TEMP TABLE {table} AS SELECT * FROM public.{table} LIMIT 0")
                )
            c.execute(
                Source.__table__.insert().values(
                    id=1,
                    created_at=DAY - timedelta(days=1),
                    url=FEED,
                    name="mock",
                    external_account=FEED,
                    provider="issuer_rss",
                    enabled=True,
                    config=dict(
                        issuer_id=ISSUER,
                        issuer_ticker="AMD",
                        research_review_kind="issuer_release",
                        research_enabled=True,
                        pipeline_tier="v2_issuer",
                        alert_enabled=False,
                    ),
                )
            )
            yield c
    finally:
        engine.dispose()


def insert(conn, index, *, meta=None, **changes):
    fields = dict(
        id=index,
        source_id=1,
        source_identity="source:1",
        title="Fictional release",
        provider_key=RELEASE,
        url=RELEASE,
        origin="ir.amd.com",
        revision=index,
        public=True,
        observed_at=DAY + timedelta(minutes=5),
        published_at=DAY,
        excerpt="Private fixture optical orders in Q1 2025.",
        metadata_json=dict(
            issuer_id=ISSUER,
            issuer_ticker="AMD",
            release_id=RELEASE,
            event_type="issuer_release",
            historical_partial=False,
            partial_history=False,
        )
        | (meta or {}),
    )
    conn.execute(MarketObservation.__table__.insert().values(fields | changes))


def readonly(conn):
    conn.commit()
    conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))


def _capture_audit(conn):
    script = (Path(__file__).parents[2] / "scripts/audit-issuer-capture.sql").read_text()
    conn.commit()
    conn.execution_options(isolation_level="AUTOCOMMIT")
    results = []
    with conn.connection.driver_connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(script)
        while True:
            if cursor.description:
                results.append(cursor.fetchall())
            if not cursor.nextset():
                break
        assert cursor.statusmessage == "ROLLBACK"
    (rows,) = results
    assert len(rows) == len(ISSUER_FEEDS) + 1
    return {row["issuer"]: row for row in rows}


def test_capture_audit_measures_only_original_arrivals(conn):
    now = conn.scalar(text("SELECT now()"))
    conn.execute(Source.__table__.update().values(last_success_at=now))
    clock = dict(observed_at=now, published_at=now - timedelta(minutes=5))
    insert(conn, 1, **clock)
    insert(conn, 2, observed_at=now, published_at=now - timedelta(hours=30))
    other = RELEASE + "-second"
    insert(
        conn,
        3,
        revision=1,
        url=other,
        provider_key=other,
        meta={"release_id": other, "publication_time_recovered": False},
        observed_at=now,
        published_at=now - timedelta(minutes=65),
    )
    insert(conn, 4, meta={"historical_partial": True}, **clock)
    insert(conn, 5, meta={"partial_history": None}, **clock)
    insert(conn, 6, observed_at=now, published_at=now + timedelta(minutes=1))
    insert(conn, 7, meta={"publication_time_recovered": True}, **clock)
    insert(conn, 8, meta={"publication_time_precision": "date"}, **clock)
    insert(conn, 9, origin="other.example", **clock)
    insert(conn, 10, meta={"discovery_only": True}, **clock)
    insert(conn, 11, public=False, **clock)
    insert(conn, 12, observed_at=now - timedelta(days=31))
    insert(conn, 13, observed_at=now + timedelta(days=1))
    invalid = RELEASE + "?tracking"
    insert(conn, 14, url=invalid, provider_key=invalid, meta={"release_id": invalid}, **clock)

    rows = _capture_audit(conn)
    expected = dict(
        measured_utc=rows["AMD"]["measured_utc"],
        issuer="AMD",
        configured=1,
        recent_poll=1,
        latest_poll_error=0,
        pending_sweeps=0,
        public_observations=11,
        excluded_identity=3,
        excluded_clock_or_import=4,
        excluded_archive_or_pre_enrollment=1,
        originals=2,
        revisions=1,
        within_30m=1,
        within_30m_fraction=0.5,
        median_minutes=35,
        p95_minutes=65,
    )
    assert rows["AMD"] == expected and rows["TOTAL"] == dict(expected, issuer="TOTAL")
    assert rows["INTC"]["configured"] == 0 and rows["INTC"]["median_minutes"] is None
    assert rows["INTC"]["p95_minutes"] is None


@pytest.mark.parametrize(
    "state, expected",
    [
        ({"poll_health": {"error": "incomplete_evidence"}}, 1),
        ({"last_error": "http_429"}, 1),
        ({"poll_health": {"error": None}, "last_error": "stale"}, 0),
    ],
)
def test_capture_audit_reports_interruptions_even_after_recent_items(conn, state, expected):
    conn.execute(Source.__table__.update().values(last_success_at=text("now()"), **state))
    rows = _capture_audit(conn)
    for row in (rows["AMD"], rows["TOTAL"]):
        assert row["recent_poll"] == 1
        assert row["latest_poll_error"] == expected


def test_capture_audit_reports_pending_sweep_once_per_source(conn):
    config = conn.scalar(select(Source.config))
    conn.execute(Source.__table__.update().values(config=config | {"issuer_pending_pages": 7}))
    now = conn.scalar(text("SELECT now()"))
    insert(conn, 1, published_at=now, observed_at=now)
    insert(conn, 2, published_at=now, observed_at=now)
    total = _capture_audit(conn)["TOTAL"]
    assert total["public_observations"] == 2
    assert total["pending_sweeps"] == 1 and total["latest_poll_error"] == 0


def test_capture_audit_tracks_fixed_issuer_bindings_and_omits_private_feeds(conn):
    now = conn.scalar(text("SELECT now()"))
    conn.execute(Source.__table__.update().values(owner_user_id=42, last_success_at=now))
    insert(conn, 1, observed_at=now, published_at=now)
    for index, (ticker, (feed, prefix, issuer)) in enumerate(ISSUER_FEEDS.items(), start=2):
        if ticker == "AMD":
            continue
        host = urlsplit(feed).hostname
        if ticker in NEWSROOMS:
            detail = "2026-12-01-fictional"
        else:
            detail = {
                "NVDA": "fictional", "TSLA": "press-release/fictional",
                "MSFT": "2026/12/01/fictional/",
                "CSCO": "y2026/m12/fictional.html", "CSX": "fictional",
            }.get(ticker, "1/fictional")
        url = f"https://{host}{prefix}{detail}"
        assert issuer_release_url(ticker, url)
        conn.execute(
            Source.__table__.insert().values(
                id=index,
                created_at=now - timedelta(days=1),
                url=feed,
                external_account=feed,
                provider="issuer_rss",
                enabled=True,
                last_success_at=now - timedelta(hours=3),
                config=dict(
                    issuer_id=issuer,
                    issuer_ticker=ticker,
                    research_review_kind="issuer_release",
                    research_enabled=True,
                    pipeline_tier="v2_issuer",
                    alert_enabled=False,
                ),
            )
        )
        insert(
            conn,
            index,
            source_id=index,
            source_identity=f"source:{index}",
            revision=1,
            origin=host,
            url=url,
            provider_key=url,
            observed_at=now,
            published_at=now,
            meta=dict(issuer_id=issuer, issuer_ticker=ticker, release_id=url),
        )
    rows = _capture_audit(conn)
    assert rows["AMD"]["configured"] == rows["AMD"]["public_observations"] == 0
    assert rows["TOTAL"]["originals"] == len(ISSUER_FEEDS) - 1
    assert rows["TOTAL"]["recent_poll"] == 0
    assert all(rows[ticker]["originals"] == 1 for ticker in ISSUER_FEEDS if ticker != "AMD")


def test_replay_preserves_original_time_and_late_corrections(conn, tmp_path):
    insert(conn, 1)
    insert(
        conn,
        2,
        observed_at=DAY + timedelta(days=2),
        eligible=False,
        excerpt="B withdrew optical orders in Q1 2025.",
    )
    insert(conn, 3, meta={"historical_partial": True})
    insert(conn, 4, public=False)
    insert(conn, 5, meta={"issuer_id": "other"})
    insert(conn, 6, observed_at=DAY + timedelta(days=4))
    insert(conn, 7, meta={"publication_time_recovered": True})
    insert(conn, 8, meta={"backfill": True})
    label = dict(source="fixture", provider_key=RELEASE, revision=1, published_at=DAY.isoformat())
    (tmp_path / "archive.jsonl").write_text(json.dumps(label))
    readonly(conn)
    report = v2_history.score(conn, tmp_path, "optical")
    first, last = report["snapshots"]
    assert [first["current_reversals"], last["current_reversals"]] == [0, 1]
    assert last["captured_revisions"] == 2
    assert last["lag_seconds_median"] == 300
    assert last["usable_lag_seconds_median"] is None
    assert last["by_primary"][0]["usable_lag_seconds_p95"] is None
    assert report["v2_snapshot"] == dict(
        clock="capture_only",
        excluded=dict(import_or_time=2, identity_or_scope=1, archive_or_pre_enrollment=1),
        originals=1,
        revisions=1,
        within_30m=1,
        within_30m_fraction=1.0,
        lag_seconds_median=300,
        lag_seconds_p95=300,
    )
    assert "Private fixture" not in json.dumps(report) and RELEASE not in json.dumps(report)
    assert conn.scalar(select(MarketObservation.id).limit(1)) is not None
    with pytest.raises(ValueError, match="Digest mismatch"):
        path = tmp_path / "manifest.json"
        path.write_text(
            json.dumps(json.loads(path.read_text()) | {"observations_sha256": "0" * 64})
        )
        v2_history.score(conn, tmp_path, "optical")


@pytest.mark.parametrize("changes", [{"enabled": False}, {"owner_user_id": 8}, {"config": {}}])
def test_requires_verified_current_public_feed(conn, tmp_path, changes):
    conn.execute(Source.__table__.update().values(**changes))
    readonly(conn)
    with pytest.raises(ValueError, match="unverified"):
        v2_history.score(conn, tmp_path, "optical")


@pytest.mark.parametrize(
    "changes",
    [
        {"meta": {"withdrawn": True, "publication_time_precision": "date"}},
        {"title": "WITHDRAWN: optical orders"},
        {"title": "DRAFT: optical orders"},
        {"title": "Private fixture optical orders in Q1 2025."},
        {"excerpt": "x" * 8000},
    ],
)
def test_ambiguous_revision_cannot_leave_old_claim_current(conn, tmp_path, changes):
    insert(conn, 1)
    insert(conn, 2, **changes)
    readonly(conn)
    with pytest.raises(ValueError, match="withdrawal|clipped"):
        v2_history.score(conn, tmp_path, "optical")


def test_no_partial_sample_or_writable_connection(conn, tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="Read-only"):
        v2_history.score(conn, tmp_path, "optical")
    insert(conn, 1)
    readonly(conn)
    monkeypatch.setattr(v2_history, "CAP", 0)
    with pytest.raises(ValueError, match="smaller"):
        v2_history.score(conn, tmp_path, "optical")


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://localhost/production",
        "postgresql://external.invalid/news_agent_discovery_replay",
        "postgresql://localhost/news_agent_discovery_replay?host=external.invalid",
    ],
)
def test_refuse_unisolated_snapshot(tmp_path, monkeypatch, url):
    monkeypatch.setenv("DISCOVERY_REPLAY_DATABASE_URL", url)
    with pytest.raises(ValueError, match="loopback"):
        v2_history.run(tmp_path, "optical")


def test_delayed_amendment_with_original_publisher_clock(conn, tmp_path):
    insert(conn, 1)
    insert(
        conn,
        2,
        observed_at=DAY + timedelta(days=2),
        eligible=False,
        excerpt="B withdrew optical orders in Q1 2025.",
    )
    readonly(conn)
    path = tmp_path / "archive.jsonl"
    original = dict(
        source="fixture", provider_key=RELEASE, revision=1, published_at=DAY.isoformat()
    )
    update = dict(
        source="fixture",
        provider_key=RELEASE,
        revision=2,
        published_at=(DAY + timedelta(days=2, minutes=-10)).isoformat(),
        retained_published_at=DAY.isoformat(),
        facts=[dict(action="withdrawal", period="Q1 2025")],
    )
    path.write_text(json.dumps(original) + "\n" + json.dumps(update))
    first, last = v2_history.score(conn, tmp_path, "optical")["snapshots"]
    assert first["archive_revisions"] == 1 and first["required_reversals"] == 0
    assert last["verified_revisions"] == 2 and last["missed_reversals"] == 0
    assert last["required_reversals"] == 1 and last["lag_seconds_p95"] == 600
    update["published_at"] = (DAY + timedelta(days=2, minutes=1)).isoformat()
    path.write_text(json.dumps(update))
    last = v2_history.score(conn, tmp_path, "optical")["snapshots"][-1]
    assert last["missed_reversals"] == 1 and last["lag_samples"] == 0
    update["revision"] = 1
    path.write_text(json.dumps(update))
    with pytest.raises(ValueError, match="Invalid input"):
        v2_history.score(conn, tmp_path, "optical")


def test_replay_pins_driver_address_before_connecting(tmp_path, monkeypatch):
    import psycopg

    class StopBeforeConnect(Exception):
        pass

    def inspect_driver(*args, **kwargs):
        assert kwargs["hostaddr"] == "127.0.0.1"
        assert kwargs["dbname"] == "news_agent_alert_tests"
        raise StopBeforeConnect

    monkeypatch.setenv("PGHOSTADDR", "192.0.2.1")
    monkeypatch.setenv("DISCOVERY_REPLAY_DATABASE_URL", safe_url())
    monkeypatch.setattr(psycopg, "connect", inspect_driver)
    with pytest.raises(StopBeforeConnect):
        v2_history.run(tmp_path, "optical")


def test_out_of_policy_archive_path_is_not_a_miss(conn, tmp_path):
    insert(conn, 1)
    path = tmp_path / "manifest.json"
    config = json.loads(path.read_text())
    config["policies"][0]["path"] = PREFIX + "444/"
    path.write_text(json.dumps(config))
    label = dict(source="fixture", provider_key=RELEASE, revision=1, published_at=DAY.isoformat())
    (tmp_path / "archive.jsonl").write_text(json.dumps(label))
    readonly(conn)
    with pytest.raises(ValueError, match="Out-of-scope"):
        v2_history.score(conn, tmp_path, "optical")


def test_audit_excludes_pre_enrollment_without_calling_it_a_slow_live_arrival(conn):
    now = conn.scalar(text("SELECT now()"))
    conn.execute(Source.__table__.update().values(created_at=now - timedelta(hours=1)))
    insert(conn, 1, observed_at=now, published_at=now - timedelta(hours=2))
    insert(conn, 2, revision=1, observed_at=now, published_at=now - timedelta(minutes=5),
           meta={"historical_partial": True})
    insert(conn, 3, revision=1, observed_at=now, published_at=now - timedelta(minutes=5),
           meta={"backfill": True})
    insert(conn, 4, revision=2, observed_at=now, published_at=now - timedelta(minutes=5))
    result = _capture_audit(conn)["AMD"]
    assert result["public_observations"] == 4
    assert result["excluded_archive_or_pre_enrollment"] == 2
    assert result["excluded_clock_or_import"] == 1
    assert result["originals"] == result["within_30m"] == 0
    assert result["revisions"] == 1
    assert result["within_30m_fraction"] is None
    assert result["median_minutes"] is result["p95_minutes"] is None


def test_replay_separates_pre_enrollment_and_zero_live_denominator(conn, tmp_path):
    conn.execute(Source.__table__.update().values(created_at=DAY + timedelta(minutes=2)))
    insert(conn, 1)  # Published before registration; arrived afterwards.
    insert(conn, 2, meta={"backfill": True})
    readonly(conn)
    result = v2_history.score(conn, tmp_path, "optical")["v2_snapshot"]
    assert result == {
        "clock": "capture_only",
        "excluded": {"archive_or_pre_enrollment": 1, "import_or_time": 1},
        "originals": 0, "revisions": 0, "within_30m": 0,
        "within_30m_fraction": None, "lag_seconds_median": None, "lag_seconds_p95": None,
    }


def test_pre_enrollment_archive_label_cannot_become_a_live_capture_miss(conn, tmp_path):
    conn.execute(Source.__table__.update().values(created_at=DAY + timedelta(minutes=2)))
    insert(conn, 1)
    label = dict(source="fixture", provider_key=RELEASE, revision=1, published_at=DAY.isoformat())
    (tmp_path / "archive.jsonl").write_text(json.dumps(label))
    readonly(conn)
    with pytest.raises(ValueError, match="Out-of-scope"):
        v2_history.score(conn, tmp_path, "optical")
