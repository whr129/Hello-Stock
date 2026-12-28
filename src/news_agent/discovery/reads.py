"""On-demand PostgreSQL discovery reads. No access to private state or V2 snapshots."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from .ranking import VERSION, rank_research

TOOLS = (
    "rank_research",
    "get_events",
    "get_themes",
    "get_companies",
    "search_evidence",
    "get_timeline",
    "get_changes",
)
VERSIONS = {"catalog": 1, "ranking": VERSION, "search": "lexical-v1", "access": 1}
CAP = 2000


class Query(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_min_length=1, str_max_length=1000, str_strip_whitespace=True
    )
    as_of: AwareDatetime | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    window: int | None = Field(default=None, ge=1, le=366, strict=True)
    baseline: AwareDatetime | None = None
    read_pin: str | None = None
    cursor: str | None = None
    limit: int = Field(default=5, ge=1, le=20, strict=True)
    target: Literal["themes", "events", "companies", "industries"] | None = None
    rank_by: str | None = None
    mode: Literal["exact", "corrections", "contrary"] | None = None
    event_ids: list[str] | None = Field(default=None, min_length=1, max_length=20)
    references: list[str] | None = Field(default=None, min_length=1, max_length=20)
    issuer: str | None = None
    company: str | None = None
    industry: str | None = None
    product: str | None = None
    theme: str | None = None
    name: str | None = None
    role: str | None = None
    event_type: str | None = None
    query: str | None = None
    source: str | None = None

    def validate_scope(self, tool: str) -> None:
        if tool not in TOOLS or self.cursor and not self.read_pin:
            raise ValueError("unknown tool or unpinned page")
        if self.window and (self.start or self.end) or bool(self.start) != bool(self.end):
            raise ValueError("conflicting period")
        if tool == "get_changes" and not self.baseline:
            raise ValueError("missing baseline")
        if (tool == "rank_research") != bool(self.target) or self.rank_by and not self.target:
            raise ValueError("missing or invalid rank target")
        if tool == "get_timeline" and not (
            self.company or self.issuer or self.theme or self.event_ids
        ):
            raise ValueError("missing timeline scope")
        if tool == "search_evidence" and not (self.query or self.issuer or self.references):
            raise ValueError("missing evidence selector")
        if self.mode == "corrections" and tool != "get_changes":
            raise ValueError("invalid correction query")
        if bool(self.references) != (self.mode == "exact") or (
            self.mode in ("exact", "contrary") and tool != "search_evidence"
        ):
            raise ValueError("invalid reference query")


def _page_key(tool: str, q: Query) -> str:
    from .writer import fingerprint

    return fingerprint(tool, q.model_dump_json(exclude={"cursor"}))


def _token(cipher: Fernet, data: dict) -> str:
    return cipher.encrypt(json.dumps(data, sort_keys=True).encode()).decode()


def _decode(cipher: Fernet, value: str, kind: str, clock: datetime) -> dict:
    data = json.loads(cipher.decrypt(value.encode()))
    if data.get("kind") != kind or clock.timestamp() >= data["expires"]:
        raise ValueError("expired or misplaced token")
    return data


def _coverage(conn: Connection, gen: int, at: datetime) -> dict:
    records = conn.execute(
        text("""
        SELECT DISTINCT ON (issuer) issuer,roster,status,complete,end_at
        FROM discovery_read_coverage
        WHERE roster_generation<=:g AND effective<=:at
          AND (generation IS NULL OR (generation<=:g AND end_at<=:at))
        ORDER BY issuer,roster_generation DESC,generation DESC
    """),
        {"g": gen, "at": at},
    ).all()
    verified = [r for r in records if r.status == "verified"]
    return {
        "screened": len(records),
        "verified": len(verified),
        "checked": sum(r.complete is True for r in verified),
        "outages": sum(r.complete is False for r in verified),
    }


def _facts(conn: Connection, gen: int, at: datetime, export: bool) -> list[dict]:
    rows = conn.execute(
        text("""
        SELECT f.*, EXISTS (
            SELECT 1 FROM discovery_read_facts later WHERE later.event=f.event
              AND later.revision>f.revision
        ) AS superseded
        FROM discovery_read_facts f
        WHERE generation<=:g AND citation_generation<=:g
          AND known_at<=:at AND observed_at<=:at AND published_at<=:at
          AND (NOT :export OR exportable)
        ORDER BY known_at DESC,generation DESC,revision DESC,event_id,ref
        LIMIT 2001
    """),
        {"g": gen, "at": at, "export": export},
    ).mappings()
    return [dict(row) for row in rows]


def _event(row: dict) -> dict:
    return dict(
        id=row["event_id"],
        event=row["event"],
        issuer=row["issuer"],
        ticker=row["ticker"],
        industry=row["industry"],
        role=row["role"],
        revision=row["revision"],
        product=row["product"],
        period=row["period"],
        action=row["action"],
        refs=[row["ref"]],
        publisher=row["publisher"],
        title=row["excerpt"],
        excerpt=row["excerpt"],
        untrusted=True,
        url=row["url"],
        link_status="unverified",
        published_at=row["published_at"].isoformat(),
        observed_at=row["observed_at"].isoformat(),
        precision=row["precision"],
        recency=row["known_at"].isoformat(),
        origins=1,
        materiality=None,
        current_warning="superseded" if row["superseded"] else None,
        withdrawn=row["validity"] == "withdrawn",
        eligible=not row["superseded"]
        and row["validity"] == "active"
        and row["stance"] != "reprint",
    )


def _bound_links(conn: Connection, at: datetime, gen: int) -> list:
    return conn.execute(
        text("""
        WITH latest AS (
            SELECT DISTINCT ON (mechanism) mechanism,id
            FROM discovery_read_support
            WHERE generation<=:gen AND known_at<=:at
            ORDER BY mechanism,revision DESC
        )
        SELECT s.*, EXISTS (
          SELECT 1 FROM discovery_read_support x WHERE x.mechanism=s.mechanism
          AND x.revision>s.revision AND x.status='suspended'
        ) AS locked
        FROM discovery_read_support s JOIN latest ON s.id=latest.id
        ORDER BY s.mechanism,s.issuer LIMIT 2001
    """),
        {"gen": gen, "at": at},
    ).all()


def _matches(row: dict, q: Query) -> bool:
    for key in ("industry", "role", "product"):
        term = getattr(q, key)
        if term and (row.get(key) or "").casefold() != term.casefold():
            return False
    who = q.issuer or q.company
    if who and who.casefold() not in {
        str(row.get(k) or "").casefold() for k in ("ticker", "issuer")
    }:
        return False
    return (not q.event_ids or row["id"] in q.event_ids or row["event"] in q.event_ids) and (
        not q.event_type or q.event_type == row["action"]
    )


def _cases(links: list, events: dict, q: Query, at: datetime) -> tuple[list, list, list, set]:
    groups = defaultdict(list)
    for link in links:
        if (not q.theme or q.theme in {link.mechanism, link.id}) and (
            not q.name or link.mechanism.casefold() == q.name.casefold()
        ):
            groups[link.mechanism].append(link)
    themes, companies, corrections, scope = [], [], [], set()
    for name, group in groups.items():
        head = group[0]
        ids = {r.event_id for r in group}
        if not ids <= events.keys():
            continue
        facts = [events[r.event_id] for r in group]
        scoped = [f for f in facts if _matches(f, q)]
        if not scoped:
            continue
        scope.update(ids)
        refs = list(dict.fromkeys(ref for fact in facts for ref in fact["refs"]))
        if head.status == "suspended":
            if q.baseline and q.baseline <= head.known_at:
                corrections.append(
                    dict(
                        id=head.id, title=f"{name} — suspended. Recheck prior evidence.", refs=refs
                    )
                )
            continue
        if head.locked or any(not fact["eligible"] for fact in facts):
            continue
        eligible = all(
            datetime.fromisoformat(f["published_at"]) >= at - timedelta(days=30) for f in facts
        )
        common = dict(
            theme=name,
            risk=head.risk,
            question=head.question,
            recency=head.known_at.isoformat(),
            eligible=eligible,
        )
        themes.append(
            dict(
                **common,
                id=head.id,
                title=name,
                refs=refs,
                independent_issuers=len({r.issuer for r in group}),
                material_change=True,
                progressions=None,
                weekly_change=None,
                active_weeks=None,
                comparable=False,
                support=sorted(ids),
            )
        )
        for row, fact in zip(group, facts, strict=True):
            if fact not in scoped:
                continue
            companies.append(
                dict(
                    **common,
                    id=f"{head.id}.{row.issuer}",
                    issuer=row.issuer,
                    title=f"{fact['ticker']} — {fact['excerpt']}",
                    role=row.role,
                    industry=fact["industry"],
                    refs=fact["refs"],
                    claim=row.event_id,
                    developments=len(ids),
                    disclosed=row.disclosed,
                    scale="commitment" if fact["action"] == "order" else "unknown",
                    materiality=None,
                )
            )
    return themes, companies, corrections, scope


def _select(
    conn: Connection,
    tool: str,
    q: Query,
    at: datetime,
    start: datetime,
    end: datetime,
    gen: int,
    export: bool,
) -> tuple[list, list, list[str]]:
    facts = _facts(conn, gen, at, export)
    if len(facts) > CAP:
        return [], [], ["bounded_scan"]
    if q.references:
        selected = {f["ref"]: _event(f) for f in facts if f["ref"] in q.references}
        if set(selected) != set(q.references):
            return [], [], ["reference_unavailable"]
        return [selected[key] for key in dict.fromkeys(q.references)], [], []
    events = {f["event_id"]: _event(f) for f in facts if f["stance"] != "reprint"}
    latest = {}
    for event in events.values():
        latest.setdefault(event["event"], event)
    links = _bound_links(conn, at, gen)
    if len(links) > CAP:
        return [], [], ["bounded_scan"]
    themes, companies, corrections, scope = _cases(links, events, q, at)
    history = [v for v in events.values() if _matches(v, q) and (not q.theme or v["id"] in scope)]
    visible = [v for v in history if latest[v["event"]] == v]
    if q.baseline and tool == "get_changes":
        start = q.baseline

    def within(row: dict) -> bool:
        return start <= datetime.fromisoformat(row["recency"]) < end

    if tool == "get_changes":
        changes = [r for r in history if within(r)]
        corrections.extend(
            r
            for r in changes
            if r["withdrawn"] or r["action"] in {"correction", "cancellation", "delay"}
        )
        corrected = {r["id"] for r in corrections}
        return (
            ([] if q.mode == "corrections" else [r for r in changes if r["id"] not in corrected]),
            corrections,
            [],
        )
    if tool == "get_timeline":
        return [r for r in history if within(r)], [], []
    if tool == "search_evidence":
        terms = (q.query or "").casefold().split()
        return (
            [
                r
                for r in visible
                if within(r)
                and all(t in r["excerpt"].casefold() for t in terms)
                and (not q.source or r["publisher"] == q.source)
                and (q.mode != "contrary" or r["action"] in {"withdrawal", "delay", "cancellation"})
            ],
            [],
            [],
        )
    if tool == "get_companies" and not q.theme:
        # Dated identity and direct disclosures are available outside approved themes.
        rows = {}
        for fact in visible:
            if fact["issuer"] and within(fact):
                rows.setdefault(fact["issuer"], fact)
        return list(rows.values()), [], []
    if tool != "rank_research":
        items = {"get_events": visible, "get_themes": themes, "get_companies": companies}[tool]
        return [item for item in items if within(item)], [], []
    industries = {}
    for fact in visible:
        if fact["industry"] and within(fact) and fact["eligible"]:
            key = fact["industry"]
            industries.setdefault(
                key,
                dict(
                    id=key,
                    title=key,
                    refs=[],
                    complete=False,
                    checked=0,
                    material=0,
                    materiality=None,
                    eligible=True,
                ),
            )
            industries[key]["refs"].extend(fact["refs"])
    if q.target == "industries":
        return [], [], ["insufficient_assessments"] if industries else []
    ranked = [
        r
        for r in {"events": visible, "themes": themes, "companies": companies}[q.target]
        if within(r)
    ]
    if q.rank_by == "novelty":
        if not q.baseline:
            raise ValueError("missing baseline")
        for row in ranked:
            row["novelty"] = (
                "unchanged"
                if datetime.fromisoformat(row["recency"]) < q.baseline
                else "first"
                if row.get("revision") == 1
                else "changed"
            )
    return (
        rank_research(
            ranked, q.target, q.rank_by, baseline=q.baseline.isoformat() if q.baseline else None
        ),
        [],
        [],
    )


def read(
    conn: Connection,
    tool: str,
    arguments: dict,
    *,
    cipher: Fernet,
    clock: datetime | None = None,
    export: bool = False,
) -> dict:
    """Use inside one short repeatable-read transaction with the restricted role."""
    now = clock or datetime.now(UTC)
    try:
        q = Query.model_validate(arguments)
        q.validate_scope(tool)
        if q.read_pin:
            pin = _decode(cipher, q.read_pin, "pin", now)
            at = datetime.fromisoformat(pin["at"])
            if (
                (q.as_of and q.as_of != at)
                or pin["versions"] != VERSIONS
                or pin["export"] != export
            ):
                raise ValueError("pin mismatch")
            token = q.read_pin
        else:
            at = (q.as_of or now).astimezone(UTC)
            pin = dict(
                at=at.isoformat(),
                generation=conn.scalar(text("SELECT generation FROM discovery_read_boundary")),
                versions=VERSIONS,
                kind="pin",
                expires=now.timestamp() + 900,
                export=export,
            )
            token = _token(cipher, pin)
        end = q.end or at
        start = q.start or end - timedelta(days=q.window or 30)
        if (
            at > now
            or end > at
            or not start < end
            or end - start > timedelta(days=366)
            or q.baseline
            and not end - timedelta(days=366) <= q.baseline < end
        ):
            raise ValueError("invalid time")
        q = q.model_copy(update={"read_pin": token})
        offset = 0
        if q.cursor:
            page = _decode(cipher, q.cursor, "cursor", now)
            if page["scope"] != _page_key(tool, q):
                raise ValueError("wrong scope")
            offset = page["offset"]
        rows, corrections, gaps = _select(conn, tool, q, at, start, end, pin["generation"], export)
        coverage = _coverage(conn, pin["generation"], at)
        if not coverage["screened"]:
            gaps.append("no_roster")
        if coverage["outages"]:
            gaps.append("incomplete_coverage")
        total = corrections + rows
        if offset and (len(total) < offset or total[offset - 1]["id"] != page["last"]):
            return {"status": "unavailable", "items": [], "corrections": []}
        cut = min(len(total), offset + q.limit)
        next_cursor = None
        if cut < len(total):
            next_cursor = _token(
                cipher,
                dict(
                    kind="cursor",
                    scope=_page_key(tool, q),
                    offset=cut,
                    last=total[cut - 1]["id"],
                    expires=pin["expires"],
                ),
            )
        return dict(
            status=(
                "unavailable" if "reference_unavailable" in gaps else "partial" if gaps else "ok"
            ),
            read_pin=token,
            as_of=at.isoformat(),
            versions=VERSIONS,
            period=dict(start=start.isoformat(), end=end.isoformat()),
            coverage=coverage,
            gaps=gaps,
            items=rows[max(0, offset - len(corrections)) : max(0, cut - len(corrections))],
            corrections=corrections[offset:cut],
            corrections_complete=cut >= len(corrections),
            next_cursor=next_cursor,
        )
    except (ValueError, InvalidToken, OverflowError):
        return {"status": "invalid", "items": [], "corrections": []}
