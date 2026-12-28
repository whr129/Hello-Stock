"""Synchronous PostgreSQL writer for isolated replay. The caller owns the transaction."""

from collections.abc import Sequence
from datetime import datetime
from hashlib import sha256
from typing import Literal

from pydantic import AwareDatetime, Field
from sqlalchemy import Connection, func, select, text
from sqlalchemy.dialects.postgresql import insert

from news_agent.discovery import models as db
from news_agent.discovery.coverage import Contract, Policy, Roster
from news_agent.discovery.extraction import NEGATIVE, Passage, extract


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


def _event(
    conn: Connection, gen: int, policy: Policy, doc: Document, article: str, row: Passage, slot: int
) -> str:
    # A scoped document may contain multiple independent rows. Only an explicit
    # commitment reference can target a correction of an earlier release.
    event = fingerprint(policy.issuer or policy.source, doc.commitment, str(slot))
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
    if (
        prior
        and prior["action"] == row.action
        and prior["product"] == doc.product
        and prior["period"] == row.period
        and prior["attributes"] == row.attributes
    ):
        previous = conn.scalar(
            select(db.passages.c.excerpt)
            .join(db.evidence, db.evidence.c.passage == db.passages.c.id)
            .where(db.evidence.c.event_id == prior["id"])
            .limit(1)
        )
        if previous == row.excerpt:
            _cite(conn, prior["id"], ref, row, "reprint")
            return "reprint"
    if prior and (prior["period"] != row.period or prior["product"] != doc.product):
        raise ValueError("commitment scope changed")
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
            dict(event_id=item, passage=ref, field=name, stance=stance, extractor="local-v1")
            for name in row.fields
        ],
    )


def _store(
    conn: Connection, gen: int, key: str, policy: Policy, doc: Document, now: datetime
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
    if not rows:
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
    statuses = [_event(conn, gen, policy, doc, article, p, i) for i, p in enumerate(rows)]
    return "reprint" if all(s == "reprint" for s in statuses) else "admitted"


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
) -> tuple[int, list[str]]:
    """Checkpoint and articles commit or abort together. A failed interval never closes a gap."""
    if not start < now or len(documents) > (100 if job == "import" else 28):
        raise ValueError("invalid interval or batch")
    if job not in {"poll", "import"} or any(d.imported != (job == "import") for d in documents):
        raise ValueError("wrong capture channel")
    lock(conn)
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
    cp = db.checkpoints
    last = conn.execute(select(cp).where(cp.c.policy == key, cp.c.job == job)).mappings().first()
    if (last["generation"] if last else 0) != expected:
        raise ValueError("stale checkpoint")
    gen = publish(conn, now, job)
    statuses = [_store(conn, gen, key, policy, doc, now) for doc in documents]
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
    return gen, statuses
