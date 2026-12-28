"""Synchronous PostgreSQL writer for isolated replay. The caller owns the transaction."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from itertools import islice
from typing import Literal

from pydantic import AwareDatetime, Field
from sqlalchemy import Connection, Row, Select, Text, func, select, text
from sqlalchemy.dialects.postgresql import insert

from news_agent.discovery import models as db
from news_agent.discovery.coverage import Contract, Policy, Roster, matches_source_url
from news_agent.discovery.dedup import Match, Record, postgres_match_sync
from news_agent.discovery.extraction import NEGATIVE, Passage, extract
from news_agent.v2.discovery import valid_embedding

_EXTRACTOR = "local-v2"


def fingerprint(*parts: str) -> str:
    return sha256(b"\0".join(p.encode() for p in parts)).hexdigest()


def lock(conn: Connection) -> None:
    # Generation allocation must serialize with commit, not just sequence allocation.
    conn.execute(text("SELECT pg_advisory_xact_lock(540144, 1)"))


def publish(conn: Connection, now: datetime, kind: str) -> int:
    if now.utcoffset() is None:
        raise ValueError("missing time zone")
    lock(conn)
    generation = (conn.scalar(select(func.max(db.generations.c.id))) or 0) + 1
    conn.execute(db.generations.insert().values(id=generation, known_at=now, kind=kind))
    return generation


def register(conn: Connection, roster: Roster, now: datetime) -> None:
    if now < roster.effective:
        raise ValueError("future activation")
    gen = publish(conn, now, "enrollment")
    latest = conn.scalar(select(func.max(db.rosters.c.effective)))
    if latest and latest >= roster.effective:
        raise ValueError("non-increasing roster date")
    conn.execute(
        db.rosters.insert().values(id=roster.version, generation=gen, effective=roster.effective)
    )
    for c in roster.companies:
        conn.execute(insert(db.companies).values(id=c.issuer).on_conflict_do_nothing())
        fields = c.model_dump(exclude={"operating", "domicile", "parent"})
        conn.execute(
            db.members.insert().values(**fields, roster=roster.version, parent=c.parent or c.issuer)
        )
    for policy in roster.sources:
        values = policy.model_dump(exclude={"uses"})
        conn.execute(
            db.policies.insert().values(
                **values,
                uses=sorted(policy.uses),
                id=fingerprint(roster.version, policy.source),
                roster=roster.version,
            )
        )


class Document(Contract):
    provider_key: str
    commitment: str
    origin: str
    product: str
    url: str
    published_at: AwareDatetime
    observed_at: AwareDatetime
    body: str = Field(max_length=200_000)
    precision: Literal["instant", "day"] = "instant"
    legacy_id: int | None = None
    imported: bool = False


@dataclass(frozen=True)
class RecordedVector:
    model: str
    available: datetime
    values: tuple[float, ...]


@dataclass(frozen=True)
class ShadowMatch:
    generation: int
    passage: str
    match: Match
    truncated: bool


@dataclass(frozen=True)
class _PeriodConflict:
    event_id: str


# Resolve the latest known revision *before* filtering its canonical evidence.
# A revoked correction must not make a superseded order eligible again.
_SHADOW_ANCHORS = text("""
    WITH latest AS (
        SELECT DISTINCT ON (e.event) e.*, g.known_at
        FROM discovery_event_revisions e
        JOIN discovery_generations g ON g.id=e.generation
        WHERE e.generation<=:gen AND g.known_at<=:now
        ORDER BY e.event, e.revision DESC
    ), anchors AS (
        SELECT e.*, l.passage, l.extractor, count(*) OVER (PARTITION BY e.id) AS originals
        FROM latest e JOIN discovery_event_evidence l ON l.event_id=e.id
        WHERE e.validity='active' AND e.product=:product
          AND (e.period=:period OR (:reversal AND e.commitment=:commitment))
          AND l.field='action' AND l.stance<>'reprint'
    ), permitted AS (
        SELECT s.*, r.generation AS enrollment, g.known_at AS registered
        FROM discovery_source_policies s
        JOIN discovery_rosters r ON r.id=s.roster
        JOIN discovery_generations g ON g.id=r.generation
        LEFT JOIN discovery_roster_members m ON m.roster=s.roster AND m.issuer=s.issuer
        WHERE s.enabled AND s.valid_from<=:now AND s.expires>:now
          AND s.uses ?& ARRAY['fetch','store','index','quote']
          AND r.generation<=:gen AND r.effective<=:now AND g.known_at<=:now
          AND ((s.issuer=:issuer AND m.status='verified') OR (s.issuer IS NULL AND s.id=:key))
    )
    SELECT e.id, e.commitment, e.action, e.attributes, e.known_at, e.period,
           a.origin, a.url, s.host, s.path, s.issuer, s.source, p.excerpt, p.model, p.embedded_at,
           CASE WHEN p.model=:model AND p.embedded_at BETWEEN e.known_at AND :now
                  AND e.extractor=:extractor AND s.uses ? 'embed' AND c.uses ? 'embed'
                THEN p.embedding::text END AS embedding
    FROM anchors e
    JOIN discovery_passages p ON p.id=e.passage
    JOIN discovery_article_revisions a ON a.id=p.article_id
    JOIN permitted s ON s.id=a.policy
    JOIN permitted c ON c.source=s.source AND c.publisher=s.publisher
                    AND c.host=s.host AND c.path=s.path
    JOIN permitted incoming ON incoming.id=:key AND incoming.roster=c.roster
    WHERE e.originals=1 AND NOT a.imported AND a.precision='instant'
      AND a.generation=e.generation AND s.enrollment<=e.generation AND s.registered<=e.known_at
      AND s.valid_from<=a.published_at AND a.published_at<=a.observed_at
      AND a.observed_at<=e.known_at
      AND length(p.excerpt) BETWEEN 1 AND least(s.quote_limit,c.quote_limit)
      AND (s.issuer IS NULL OR EXISTS (
          SELECT 1 FROM discovery_event_companies ec WHERE ec.event_id=e.id AND ec.issuer=s.issuer
      ))
    ORDER BY (e.commitment=:commitment) DESC, e.known_at DESC, e.id
""")


def _shadow(
    conn: Connection,
    gen: int,
    policy: Policy,
    key: str,
    doc: Document,
    row: Passage,
    ref: str,
    now: datetime,
    vectors: Mapping[str, RecordedVector],
) -> ShadowMatch:
    """Compare one issuer and product. Only exact-ID reversals can cross periods.

    The comparison cannot write a link, change the event key or supply a vote.
    An unavailable vector leaves exact and lexical comparisons intact.
    """
    if doc.precision != "instant":
        return ShadowMatch(gen, ref, Match("unresolved", None, "time_precision"), False)
    embed = policy.allows(now, "embed")
    vector = vectors.get(fingerprint(row.excerpt)) if embed else None
    if vector and (
        not isinstance(vector.model, str)
        or not vector.model.strip()
        or vector.available.utcoffset() is None
        or vector.available > now
        or not valid_embedding(vector.values)
    ):
        vector = None
    if vector:
        conn.execute(
            db.passages.update()
            .where(db.passages.c.id == ref)
            .values(embedding=list(vector.values), model=vector.model, embedded_at=now)
        )
    issuer = policy.issuer or policy.source
    incoming = Record(
        ref,
        row.excerpt,
        issuer,
        doc.product,
        row.period,
        row.action,
        now,
        order_id=doc.commitment,
        origin_id=doc.origin,
        complete=False,
        amount=Decimal(row.attributes["amount"]) if "amount" in row.attributes else None,
        unit=row.attributes.get("currency"),
        vector=vector.values if vector else None,
        model=vector.model if vector else None,
        embedded_at=now if vector else None,
    )
    # Stream in priority order so a denied URL cannot use a slot or signal truncation.
    with conn.execute(
        _SHADOW_ANCHORS.execution_options(yield_per=100),
        dict(
            gen=gen,
            product=doc.product,
            period=row.period,
            reversal=row.action in NEGATIVE | {"correction"},
            key=key,
            issuer=policy.issuer,
            now=now,
            commitment=doc.commitment,
            model=incoming.model,
            extractor=_EXTRACTOR,
        ),
    ) as stream:
        permitted = (r for r in stream if matches_source_url(r.url, r.host, r.path))
        rows = list(islice(permitted, 501))
    anchors = [
        Record(
            r.id,
            r.excerpt,
            r.issuer or r.source,
            doc.product,
            r.period,
            r.action,
            r.known_at,
            order_id=r.commitment,
            origin_id=r.origin,
            complete=False,
            amount=Decimal(r.attributes["amount"]) if "amount" in r.attributes else None,
            unit=r.attributes.get("currency"),
            vector=tuple(json.loads(r.embedding)) if r.embedding else None,
            model=r.model,
            embedded_at=r.embedded_at,
        )
        for r in rows[:500]
    ]
    return ShadowMatch(gen, ref, postgres_match_sync(conn, incoming, anchors), len(rows) > 500)


def _event(
    conn: Connection,
    gen: int,
    policy: Policy,
    doc: Document,
    article: str,
    row: Passage,
    *,
    key: str,
    now: datetime,
    shadow: list[ShadowMatch] | None,
    embeddings: Mapping[str, RecordedVector],
) -> str | _PeriodConflict:
    # Retain the original single-statement identifier. Sentence order cannot
    # reliably identify a commitment when a publisher edits a multi-row release.
    event = fingerprint(policy.issuer or policy.source, doc.commitment, "0")
    prior = (
        conn.execute(
            select(db.events)
            .where(db.events.c.event == event)
            .order_by(db.events.c.revision.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if prior and doc.imported:
        return "archival_only"
    revision = prior["revision"] + 1 if prior else 1
    ref = fingerprint(article, str(row.offset))
    conn.execute(
        db.passages.insert().values(
            id=ref,
            article_id=article,
            field="statement",
            start_offset=row.offset,
            end_offset=row.offset + len(row.excerpt),
            excerpt=row.excerpt,
        )
    )
    diagnostic = None
    if shadow is not None and not doc.imported:
        diagnostic = _shadow(conn, gen, policy, key, doc, row, ref, now, embeddings)
    if prior:
        if prior["product"] != doc.product:
            return "unresolved"
        # Compare against all versions before advancing the chain. A delayed copy
        # belongs to the original event even if that event has since been withdrawn.
        history = conn.execute(
            text("""
            SELECT e.id, p.excerpt, a.published_at, a.observed_at, a.precision, a.imported,
                   a.policy, a.provider_key, a.url, a.origin
            FROM discovery_event_revisions e
            JOIN discovery_event_evidence l ON l.event_id=e.id
            JOIN discovery_passages p ON p.id=l.passage
            JOIN discovery_article_revisions a ON a.id=p.article_id
            WHERE e.event=:event AND l.field='action' AND l.stance<>'reprint'
            ORDER BY e.revision DESC
        """),
            dict(event=event),
        ).all()
        for older in history:
            if older.excerpt == row.excerpt:
                if shadow is not None and diagnostic is not None:
                    shadow.append(diagnostic)
                _cite(conn, older.id, ref, row, "reprint")
                return "reprint"
        if history and doc.published_at < history[0].published_at:
            return "unresolved"
        if prior["period"] != row.period:
            # Only a revision of the same primary disclosure can override a
            # period disagreement. A second release can flag a disputed case.
            if (
                not history
                or history[0].id != prior["id"]
                or row.action not in NEGATIVE | {"correction"}
                or not policy.issuer
            ):
                return "unresolved"
            old = history[0]
            if (
                old.imported
                or old.policy != key
                or old.origin != doc.origin
                or old.precision != "instant"
                or doc.precision != "instant"
                or old.observed_at >= doc.observed_at
            ):
                return "unresolved"
            if old.provider_key != doc.provider_key or old.url != doc.url:
                return _PeriodConflict(prior["id"])
        if prior["reason"] == "correction" and row.action not in NEGATIVE | {"correction"}:
            return "unresolved"
    if shadow is not None and diagnostic is not None:
        shadow.append(diagnostic)
    if row.action in NEGATIVE or row.action == "correction":
        stance = "correction"
    else:
        stance = "support"
    item = fingerprint(event, str(revision))
    conn.execute(
        db.events.insert().values(
            id=item,
            generation=gen,
            event=event,
            revision=revision,
            previous=prior["id"] if prior else None,
            commitment=doc.commitment,
            validity="withdrawn" if row.action == "withdrawal" else "active",
            family="disclosure",
            action=row.action,
            product=doc.product,
            period=row.period,
            attributes=row.attributes,
            reason=stance,
        )
    )
    _cite(conn, item, ref, row, stance)
    if policy.issuer:
        role = conn.scalar(
            select(db.members.c.role)
            .where(db.members.c.issuer == policy.issuer)
            .join(db.rosters, db.rosters.c.id == db.members.c.roster)
            .order_by(db.rosters.c.generation.desc())
            .limit(1)
        )
        conn.execute(
            db.participants.insert().values(event_id=item, issuer=policy.issuer, role=role)
        )
    if prior:
        # Even a positive amendment must not leave a superseded approval in circulation.
        from news_agent.discovery.publication import invalidate

        invalidate(conn, prior["id"], gen, "superseded")
    return stance


def _cite(conn: Connection, item: str, ref: str, row: Passage, stance: str) -> None:
    conn.execute(
        db.evidence.insert(),
        [
            dict(event_id=item, passage=ref, field=name, stance=stance, extractor=_EXTRACTOR)
            for name in row.fields
        ],
    )


def _store(
    conn: Connection,
    gen: int,
    key: str,
    policy: Policy,
    doc: Document,
    now: datetime,
    *,
    shadow: list[ShadowMatch] | None = None,
    embeddings: Mapping[str, RecordedVector] | None = None,
) -> str:
    if (
        doc.published_at > doc.observed_at
        or doc.observed_at > now
        or not policy.admits(doc.url, now)
        or not policy.allows(now, "index", "quote")
        or not doc.imported
        and doc.published_at < policy.valid_from
    ):
        return "excluded"
    rows = extract(doc.body, product=doc.product, limit=policy.quote_limit)
    # A document with several statements needs explicit per-row commitment IDs.
    if len(rows) != 1:
        return "unresolved"
    articles = db.articles.c
    previous = (
        conn.execute(
            select(db.articles)
            .where(articles.policy == key, articles.provider_key == doc.provider_key)
            .order_by(articles.revision.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    digest = fingerprint(doc.body, doc.commitment, doc.product, doc.origin)
    if previous and previous["fingerprint"] == digest:
        return "duplicate"
    revision = previous["revision"] + 1 if previous else 1
    article = fingerprint(key, doc.provider_key, str(revision))
    with conn.begin_nested() as savepoint:
        conn.execute(
            db.articles.insert().values(
                id=article,
                generation=gen,
                policy=key,
                revision=revision,
                fingerprint=digest,
                **doc.model_dump(exclude={"body", "product", "commitment"}),
            )
        )
        status = _event(
            conn,
            gen,
            policy,
            doc,
            article,
            rows[0],
            key=key,
            now=now,
            shadow=shadow,
            embeddings=embeddings or {},
        )
        if status == "unresolved" or isinstance(status, _PeriodConflict):
            # Roll back the provisional citation so a retry cannot report a duplicate.
            savepoint.rollback()
    if isinstance(status, _PeriodConflict):
        # The safety hold must survive rollback of the unverified link.
        from news_agent.discovery.publication import invalidate

        invalidate(conn, status.event_id, gen, "period_conflict")
        return "unresolved"
    if status == "unresolved":
        return status
    return "reprint" if status == "reprint" else "admitted"


def _policy(conn: Connection, source: str, now: datetime) -> tuple[str, Policy]:
    roster = conn.scalar(select(db.rosters.c.id).order_by(db.rosters.c.generation.desc()).limit(1))
    key = fingerprint(roster, source) if roster else ""
    record = (
        conn.execute(select(db.policies).where(db.policies.c.id == key)).mappings().one_or_none()
    )
    if not record:
        raise ValueError("unknown source")
    policy = Policy(**{k: v for k, v in record.items() if k in Policy.model_fields})
    if not policy.allows(now, "store", "fetch"):
        raise PermissionError("expired source")
    return key, policy


def capture(
    conn: Connection,
    source: str,
    documents: Sequence[Document],
    *,
    now: datetime,
    start: datetime,
    expected: int = 0,
    cursor: str = "",
    complete: bool = True,
    job: str = "poll",
    shadow: list[ShadowMatch] | None = None,
    embeddings: Mapping[str, RecordedVector] | None = None,
) -> tuple[int, list[str]]:
    """Checkpoint and articles commit together. Discard shadow diagnostics on rollback."""
    if not start < now or len(documents) > (100 if job == "import" else 28):
        raise ValueError("invalid interval or batch")
    if job not in {"poll", "import"} or any(d.imported != (job == "import") for d in documents):
        raise ValueError("wrong capture channel")
    lock(conn)
    key, policy = _policy(conn, source, now)
    cp = db.checkpoints
    last = conn.execute(select(cp).where(cp.c.policy == key, cp.c.job == job)).mappings().first()
    if (last["generation"] if last else 0) != expected:
        raise ValueError("stale checkpoint")
    gen = publish(conn, now, job)
    diagnostics = [] if shadow is not None else None
    statuses = [
        _store(conn, gen, key, policy, doc, now, shadow=diagnostics, embeddings=embeddings)
        for doc in documents
    ]
    complete = complete and not set(statuses).intersection({"unresolved", "excluded"})
    if job == "poll":
        conn.execute(
            db.intervals.insert().values(
                policy=key,
                generation=gen,
                start_at=start,
                end_at=now,
                complete=complete,
                reason="ok" if complete else "gap",
            )
        )
    saved = cursor if complete else (last["cursor"] if last else "")
    values = dict(cursor=saved, generation=gen, complete=complete)
    conn.execute(
        insert(cp)
        .values(policy=key, job=job, **values)
        .on_conflict_do_update(index_elements=[cp.c.policy, cp.c.job], set_=values)
    )
    if shadow is not None and diagnostics:
        shadow.extend(diagnostics)
    return gen, statuses


class BackfillManifest(Contract):
    """Sealed inventory of public V2 revision IDs and digests supplied to every retry."""

    policy_id: str
    source: str
    source_id: int = Field(gt=0)
    product: str
    rows: tuple[tuple[int, str], ...]

    @property
    def job(self) -> str:
        return "legacy-v1:" + fingerprint(self.model_dump_json())


def _legacy_policy(conn: Connection, source: str, now: datetime) -> tuple[str, Policy]:
    if conn.scalar(text("SELECT current_database()")) != "news_agent_alert_tests":
        raise PermissionError("isolated legacy rehearsal only")
    key, policy = _policy(conn, source, now)
    if not policy.allows(now, "store", "index", "quote"):
        raise PermissionError("missing import permission")
    return key, policy


def _legacy_rows(source_id: int) -> Select:
    # Read only captured revision excerpts, never the mutable articles table.
    from news_agent.storage.models import Source
    from news_agent.v2.models import MarketObservation

    o = MarketObservation.__table__.c
    s = Source.__table__.c
    # A V2 fingerprint may predate shortening or an authorized date repair.
    # Bind the actual available passage and access-relevant fields as well.
    payload = func.jsonb_build_array(
        o.provider_key,
        o.revision,
        o.fingerprint,
        o.url,
        o.origin,
        o.excerpt,
        func.extract("epoch", o.published_at),
        func.extract("epoch", o.observed_at),
        o.metadata_json["issuer_id"],
        o.metadata_json["publication_time_precision"],
    ).cast(Text)
    seal = func.encode(func.sha256(func.convert_to(payload, "UTF8")), "hex")
    return (
        select(
            o.id,
            o.provider_key,
            o.revision,
            o.fingerprint,
            seal.label("seal"),
            o.url,
            o.published_at,
            o.observed_at,
            o.origin,
            o.excerpt,
            o.metadata_json,
        )
        .join(Source.__table__, s.id == o.source_id)
        .where(
            o.source_id == source_id,
            o.source_identity == f"source:{source_id}",
            s.enabled,
            s.owner_user_id.is_(None),
            o.public,
            s.provider != "gdelt_gal",
        )
    )


def freeze_legacy(
    conn: Connection, *, source: str, source_id: int, product: str, now: datetime
) -> BackfillManifest:
    """Freeze visible keys in one statement. A later commit needs a separate tail manifest."""
    key, _ = _legacy_policy(conn, source, now)
    available = _legacy_rows(source_id).subquery()
    rows = conn.execute(
        select(available.c.id, available.c.seal).order_by(
            available.c.provider_key, available.c.revision, available.c.id
        )
    )
    return BackfillManifest(
        source=source,
        source_id=source_id,
        product=product,
        policy_id=key,
        rows=tuple((row.id, row.seal) for row in rows),
    )


def _legacy_document(
    row: Row, manifest: BackfillManifest, policy: Policy, now: datetime
) -> Document | str:
    metadata = row.metadata_json
    if metadata.get("discovery_only") or metadata.get("withdrawn"):
        return "excluded:ineligible"
    if policy.issuer and metadata.get("issuer_id") != policy.issuer:
        return "excluded:wrong_issuer"
    if not row.url or not policy.admits(row.url, now):
        return "excluded:permission"
    if (
        not row.published_at
        or row.published_at > row.observed_at
        or row.observed_at > now
        or metadata.get("publication_time_recovered")
    ):
        return "unresolved:time"
    if not (row.excerpt or "").strip() or len(row.excerpt) >= 8000 or not row.origin.strip():
        return "unresolved:excerpt"
    # Never target a live order or replace a newer disclosure. Keep every archived
    # revision individually addressable even when a different policy sees the same text.
    scoped = "legacy-v1:" + fingerprint(
        str(manifest.source_id), row.provider_key, str(row.revision), manifest.product
    )
    return Document(
        provider_key=scoped,
        commitment=scoped,
        origin=row.origin,
        product=manifest.product,
        published_at=row.published_at,
        observed_at=now,
        body=row.excerpt,
        url=row.url,
        legacy_id=row.id,
        imported=True,
        precision="instant" if metadata.get("publication_time_precision") == "instant" else "day",
    )


def transfer_legacy(
    conn: Connection,
    manifest: BackfillManifest,
    *,
    now: datetime,
    size: int = 100,
) -> dict:
    """Apply one idempotent batch. Persist counts, reasons and position in the same transaction."""
    from news_agent.v2.models import MarketObservation

    if not 1 <= size <= 100:
        raise ValueError("expected 1 to 100 rows")
    lock(conn)
    key, policy = _legacy_policy(conn, manifest.source, now)
    if key != manifest.policy_id:
        raise ValueError("manifest policy changed")
    cp = db.checkpoints
    job = manifest.job
    saved = conn.scalar(select(cp.c.cursor).where(cp.c.policy == key, cp.c.job == job))
    state = (
        json.loads(saved)
        if saved
        else {
            "total": len(manifest.rows),
            "position": 0,
            "admitted": 0,
            "excluded": 0,
            "duplicate": 0,
            "unresolved": 0,
            "reasons": {},
            "finished": False,
        }
    )
    if state["finished"]:
        return state
    batch = manifest.rows[state["position"] : state["position"] + size]
    gen = publish(conn, now, "import")
    legacy = _legacy_rows(manifest.source_id).where(MarketObservation.id.in_([i for i, _ in batch]))
    available = {r.id: r for r in conn.execute(legacy.with_for_update(read=True))}
    for identity, digest in batch:
        row = available.get(identity)
        if row is None:
            outcome = "excluded:inaccessible"
        elif not row.fingerprint.strip() or row.seal != digest:
            outcome = "unresolved:revision"
        else:
            doc = _legacy_document(row, manifest, policy, now)
            if isinstance(doc, str):
                outcome = doc
            else:
                outcome = _store(conn, gen, key, policy, doc, now)
                if outcome == "unresolved":
                    outcome = "unresolved:extraction"
        category, _, reason = outcome.partition(":")
        state[category] += 1
        if reason:
            reasons = state["reasons"]
            reasons[reason] = reasons.get(reason, 0) + 1
        state["position"] += 1
    state["finished"] = state["position"] == state["total"]
    values = dict(
        generation=gen,
        cursor=json.dumps(state, sort_keys=True),
        complete=state["finished"] and state["unresolved"] == 0 and state["excluded"] == 0,
    )
    conn.execute(
        insert(cp)
        .values(policy=key, job=job, **values)
        .on_conflict_do_update(index_elements=[cp.c.policy, cp.c.job], set_=values)
    )
    return state


def reconcile_archive(
    conn: Connection,
    source: str,
    inventory: Mapping[str, str] | None,
    *,
    start: datetime,
    now: datetime,
) -> dict:
    """Compare independent provider-key → latest document digest to live capture.

    Missing archives and broken polls stay visible. This diagnostic never
    promotes coverage, moves the capture cursor, or treats imports as live.
    """
    if start >= now:
        raise ValueError("invalid inventory interval")
    key, policy = _policy(conn, source, now)
    if not policy.allows(now, "index"):
        raise PermissionError("no archive comparison")
    a = db.articles.c
    editions = (
        select(
            a.provider_key,
            a.fingerprint,
            a.published_at,
            func.row_number()
            .over(partition_by=a.provider_key, order_by=a.revision.desc())
            .label("rank"),
        )
        .join(db.generations, db.generations.c.id == a.generation)
        .where(a.policy == key, ~a.imported, db.generations.c.known_at <= now)
        .subquery()
    ).c
    observed = dict(
        conn.execute(
            select(editions.provider_key, editions.fingerprint).where(
                editions.rank == 1,
                editions.published_at > start,
                editions.published_at <= now,
            )
        ).all()
    )
    intervals = db.intervals.c
    through = start
    for lower, upper in conn.execute(
        select(intervals.start_at, intervals.end_at)
        .where(
            intervals.policy == key,
            intervals.complete,
            intervals.end_at > start,
            intervals.end_at <= now,
        )
        .order_by(intervals.start_at)
    ):
        if lower > through:
            break
        through = max(through, upper)
    if inventory is None:
        return {"status": "unverified", "checked_through": through, "captured": len(observed)}
    missing = sorted(inventory.keys() - observed.keys())
    changed = sorted(k for k in inventory.keys() & observed.keys() if inventory[k] != observed[k])
    extra = sorted(observed.keys() - inventory.keys())
    return {
        "status": "gap" if missing or changed or extra or through < now else "matched",
        "checked_through": through,
        "captured": len(observed),
        "missing": missing,
        "changed": changed,
        "unexpected": extra,
    }
