"""Replay a bounded snapshot of public V2 issuer observations in memory."""

import argparse
import json
import os
import re
from collections import Counter
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from sqlalchemy import Connection, create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from news_agent.discovery.coverage import Policy
from news_agent.evaluation.discovery.replay import Expected, Manifest, Observation, evaluate
from news_agent.storage.models import Source
from news_agent.v2.models import MarketObservation
from news_agent.v2.pilot_sources import ISSUER_FEEDS, issuer_release_url, issuer_source_ticker

CAP = 2000


def _snapshot(
    conn: Connection,
    manifest: Manifest,
    now: datetime,
    product: str,
    excluded: Counter[str],
    lag: list[float],
    counts: Counter[str],
    enrollments: dict[str, datetime | None],
) -> bytes:
    if manifest.dataset == "synthetic" or not product.strip():
        raise ValueError("Expected a development or holdout pack and a product")
    policies = {p.issuer: p for p in manifest.policies}
    if len(policies) != len(manifest.policies) or None in policies:
        raise ValueError("Expected one primary policy per issuer")
    feeds = {}
    for ticker, (url, _, issuer) in ISSUER_FEEDS.items():
        if issuer in policies:
            p = policies[issuer]
            if p.host != urlsplit(url).hostname or not p.allows(
                now, "fetch", "store", "index", "quote"
            ):
                raise ValueError("Review current issuer rights")
            feeds[url] = ticker
    if len(feeds) != len(policies):
        raise ValueError("Unknown issuer")
    s = Source.__table__.c
    sources = conn.execute(
        select(
            s.id, s.owner_user_id, s.enabled, s.url, s.external_account, s.provider, s.config,
            s.created_at
        ).where(s.url.in_(feeds), s.enabled, s.owner_user_id.is_(None), s.provider == "issuer_rss")
    ).all()
    if len(sources) != len(feeds) or any(issuer_source_ticker(s) != feeds[s.url] for s in sources):
        raise ValueError("Missing or unverified public issuer feed")
    bindings = {s.id: feeds[s.url] for s in sources}
    for source in sources:
        policy = policies[ISSUER_FEEDS[bindings[source.id]][2]]
        enrollments[policy.source] = source.created_at
    o = MarketObservation.__table__.c
    rows = conn.execute(
        select(
            o.source_id,
            o.source_identity,
            o.url,
            o.provider_key,
            o.revision,
            o.origin,
            o.metadata_json,
            o.observed_at,
            o.published_at,
            o.id,
            o.title.op("~*")(r"^\s*withdrawn\s*:").label("withdrawn"),
        )
        .where(o.source_id.in_(bindings), o.public, o.observed_at <= manifest.cutoffs[-1])
        .order_by(o.source_id, o.provider_key, o.revision)
        .limit(CAP + 1)
    )
    admitted = []
    for n, row in enumerate(rows, 1):
        if n > CAP:
            raise ValueError("Use a smaller isolated snapshot")
        ticker = bindings[row.source_id]
        policy = policies[ISSUER_FEEDS[ticker][2]]
        enrolled_at = enrollments[policy.source]
        meta = row.metadata_json
        if (
            row.source_identity != f"source:{row.source_id}"
            or row.provider_key != row.url
            or row.origin != policy.host
            or not row.url
            or not issuer_release_url(ticker, row.url)
            or not policy.admits(row.url, row.observed_at)
            or not isinstance(meta, dict)
            or meta.get("issuer_id") != policy.issuer
            or meta.get("issuer_ticker") != ticker
            or meta.get("release_id") != row.url
            or meta.get("event_type") != "issuer_release"
            or meta.get("discovery_only")
        ):
            excluded["identity_or_scope"] += 1
            continue
        if meta.get("withdrawn") or row.withdrawn:
            # A withdrawn title can accompany an old positive excerpt even when
            # the new timestamp is unusable. Do not leave its predecessor current.
            raise ValueError("Title withdrawal requires independent revision review")
        if (
            type(meta.get("historical_partial")) is not bool
            or type(meta.get("partial_history")) is not bool
            or enrolled_at is None
            or meta.get("publication_time_recovered")
            or meta.get("backfill")
            or meta.get("publication_time_precision") not in (None, "instant")
            or not row.published_at
            or row.published_at > row.observed_at
            or not policy.allows(row.published_at, "fetch", "store", "index", "quote")
        ):
            excluded["import_or_time"] += 1
            continue
        if (
            meta["historical_partial"]
            or meta["partial_history"]
            or row.published_at < enrolled_at
        ):
            excluded["archive_or_pre_enrollment"] += 1
            continue
        admitted.append((row, policy))
    # Keep rejected text out of memory. Both reads use the same frozen snapshot.
    bodies = {
        record.id: record
        for record in conn.execute(
            select(o.id, o.title, o.excerpt).where(o.id.in_([r.id for r, _ in admitted]), o.public)
        )
    }
    result = bytearray()
    for row, policy in admitted:
        title = (bodies[row.id].title or "").strip()
        body = bodies[row.id].excerpt or ""
        excerpt = body.strip()
        if (
            not title
            or re.match(r"draft\s*:", title, re.I)
            or len(excerpt) < 30
            or len(body) >= 8000
            or " ".join(title.casefold().split()) == " ".join(excerpt.casefold().split())
        ):
            raise ValueError("Draft, missing or potentially clipped issuer excerpt")
        # Later revisions can carry the original publication timestamp. Including
        # them here would inflate the lag observed for first announcements.
        if row.revision == 1:
            lag.append((row.observed_at - row.published_at).total_seconds())
        else:
            counts["revisions"] += 1
        obs = Observation(
            source=policy.source,
            issuer=policy.issuer,
            url=row.url,
            provider_key=row.provider_key,
            revision=row.revision,
            product=product,
            published_at=row.published_at.astimezone(UTC),
            observed_at=row.observed_at.astimezone(UTC),
            body=body,
        )
        result.extend(obs.model_dump_json().encode() + b"\n")
    return bytes(result)


def _in_scope(policy: Policy, label: Expected) -> bool:
    return any(
        issuer == policy.issuer
        and issuer_release_url(ticker, label.provider_key)
        and policy.admits(label.provider_key, label.published_at)
        for ticker, (_, _, issuer) in ISSUER_FEEDS.items()
    )


def score(conn: Connection, folder: Path, product: str) -> dict:
    """Report retrospective extraction and arrival times. No inferred processing times."""
    if conn.scalar(text("SHOW transaction_read_only")) != "on":
        raise ValueError("Read-only transaction required")
    if conn.get_isolation_level() not in {"REPEATABLE READ", "SERIALIZABLE"}:
        raise ValueError("Frozen snapshot required")
    excluded = Counter()
    lag = []
    counts = Counter()
    enrollments: dict[str, datetime | None] = {}
    report = evaluate(
        folder,
        capture=lambda m, now: _snapshot(conn, m, now, product, excluded, lag, counts, enrollments),
        check_label=lambda policy, label: (
            _in_scope(policy, label)
            and enrollments.get(policy.source) is not None
            and label.published_at >= enrollments[policy.source]
        ),
    )
    lag.sort()
    within_30m = sum(seconds <= 1800 for seconds in lag)
    report["v2_snapshot"] = {
        "clock": "capture_only",
        "excluded": dict(excluded),
        "originals": len(lag),
        "revisions": counts["revisions"],
        "within_30m": within_30m,
        "within_30m_fraction": within_30m / len(lag) if lag else None,
        "lag_seconds_median": median(lag) if lag else None,
        "lag_seconds_p95": lag[ceil(0.95 * len(lag)) - 1] if lag else None,
    }
    for snapshot in report["snapshots"]:
        for metrics in [snapshot, *snapshot["by_primary"]]:
            metrics["usable_lag_seconds_median"] = metrics["usable_lag_seconds_p95"] = None
    return report


def run(folder: Path, product: str) -> dict:
    url = make_url(os.environ["DISCOVERY_REPLAY_DATABASE_URL"])
    if (
        url.get_backend_name() != "postgresql"
        or url.host not in {"127.0.0.1", "localhost"}
        or url.database not in {"news_agent_alert_tests", "news_agent_discovery_replay"}
        or url.query
    ):
        raise ValueError("Dedicated loopback snapshot required")
    # A libpq hostaddr inherited from the environment can override a loopback host.
    engine = create_engine(
        url.set(drivername="postgresql+psycopg"),
        connect_args={"hostaddr": "127.0.0.1"},
        hide_parameters=True,
    )
    try:
        with engine.begin() as conn:
            conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            conn.execute(text("SET LOCAL statement_timeout = '10s'"))
            return score(conn, folder, product)
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--product", required=True)
    args = parser.parse_args()
    try:
        report = run(args.folder, args.product)
    except (KeyError, SQLAlchemyError, ValueError, OSError):
        parser.error("Check the isolated snapshot, source rights, revision integrity and inputs")
    print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
