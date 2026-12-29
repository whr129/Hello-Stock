"""On-demand PostgreSQL discovery reads. No access to private state or V2 snapshots."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from .exposure import conflicting_subject, indirect_path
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
        if self.company and self.issuer:
            raise ValueError("ambiguous issuer")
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


def _coverage(
    conn: Connection, gen: int, at: datetime, start: datetime, end: datetime
) -> tuple[dict, dict[str, dict[str, bool]]]:
    # Keep companies with no poll yet, and never carry a dropped issuer into a new roster.
    records = conn.execute(
        text("""
        WITH roster_at AS (
            SELECT roster FROM discovery_read_coverage
            WHERE roster_generation<=:g AND effective<=:at AND registered_at<=:at
            ORDER BY roster_generation DESC LIMIT 1
        ), periods AS (
            SELECT issuer,status,industry,policy,source_start,permitted,complete,generation,
                CASE WHEN generation<=:g AND covered_known_at<=:at AND end_at<=:at
                     AND end_at>greatest(effective,registered_at,source_start)
                     THEN tstzrange(greatest(start_at,effective,registered_at,source_start),end_at)
                END AS span
            FROM discovery_read_coverage JOIN roster_at USING (roster)
        ), reviewed AS (
            SELECT *, range_agg(span) FILTER (WHERE permitted AND complete) OVER (
                PARTITION BY policy ORDER BY generation DESC
                ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
            ) AS later
            FROM periods
        ), covered AS (
            SELECT issuer,status,industry,source_start,
                range_agg(span) FILTER (WHERE permitted AND complete) AS intervals,
                range_agg(tstzmultirange(span) - coalesce(later, '{}'::tstzmultirange))
                    FILTER (WHERE NOT complete AND span IS NOT NULL) AS gaps,
                bool_or(permitted) AS permitted
            FROM reviewed GROUP BY issuer,status,industry,policy,source_start
        ), clipped AS (
            SELECT *, intervals * tstzmultirange(tstzrange(:start,:end)) AS observed
            FROM covered
        ), by_source AS (
            SELECT issuer,status,industry,source_start<:end AS expected,source_start<:at AS active,
                intervals && tstzrange(:start,:end) AS polled,
                intervals @> tstzrange(:start,:end) AS covered_period,
                CASE WHEN lower(observed)=:start AND observed @> range_merge(observed)
                     THEN upper(observed) ELSE :start END AS covered_until,
                NOT coalesce(permitted,false) OR gaps && tstzrange(:start,:end) AS unavailable,
                intervals @> tstzrange(:prior,:at)
                    AND NOT coalesce(gaps && tstzrange(:prior,:at),false) AS comparable,
                intervals @> tstzrange(:quarter,:at)
                    AND NOT coalesce(gaps && tstzrange(:quarter,:at),false) AS quarter
            FROM clipped
        )
        SELECT issuer,status,industry,
               bool_and(coalesce(polled,false)) FILTER (WHERE expected) AS polled,
               bool_and(coalesce(covered_period,false)) FILTER (WHERE expected) AS covered_period,
               min(covered_until) FILTER (WHERE expected) AS covered_until,
               bool_or(coalesce(unavailable,false)) FILTER (WHERE expected) AS unavailable,
               bool_and(coalesce(comparable,false)) FILTER (WHERE active) AS comparable,
               bool_and(coalesce(quarter,false)) FILTER (WHERE active) AS quarter
        FROM by_source GROUP BY issuer,status,industry
    """),
        dict(
            g=gen,
            at=at,
            start=start,
            end=end,
            prior=at - timedelta(days=14),
            quarter=at - timedelta(days=90),
        ),
    ).all()
    verified = [r for r in records if r.status == "verified"]
    checked = [r for r in verified if r.polled and not r.unavailable]
    industries = defaultdict(dict)
    for r in verified:
        industries[r.industry][r.issuer] = bool(r.covered_period and not r.unavailable)
    coverage = {
        "screened": len(records),
        "verified": len(verified),
        "checked": len(checked),
        "covered_period": sum(bool(r.covered_period) for r in checked),
        "outages": sum(bool(r.unavailable) for r in verified),
        "comparable_14d": sum(bool(r.comparable) for r in checked),
        "continuous_90d": sum(bool(r.quarter) for r in checked),
    }
    # Only a trailing poll lag qualifies. Missing starts, holes and outages block the hint.
    if verified and len(checked) == len(verified):
        through = min(r.covered_until for r in checked)
        if start < through < end:
            coverage["covered_through"] = through.astimezone(UTC).isoformat()
    return coverage, industries


def _discovery_only(conn: Connection, gen: int, at: datetime, subject: str) -> bool:
    matches = conn.execute(
        text("""
        WITH roster_at AS (
            SELECT roster FROM discovery_read_coverage
            WHERE roster_generation<=:g AND effective<=:at AND registered_at<=:at
            ORDER BY roster_generation DESC LIMIT 1
        )
        SELECT DISTINCT issuer,status
        FROM discovery_read_coverage JOIN roster_at USING (roster)
        WHERE lower(issuer)=lower(:subject) OR lower(ticker)=lower(:subject)
            OR EXISTS (
                SELECT 1 FROM jsonb_array_elements_text(aliases) alias
                WHERE lower(alias)=lower(:subject)
            )
        LIMIT 2
        """),
        {"g": gen, "at": at, "subject": subject},
    ).all()
    return len(matches) == 1 and matches[0].status == "discovery_only"


def _facts(
    conn: Connection,
    gen: int,
    at: datetime,
    export: bool,
    references: list[str] | None,
    start: datetime,
    include_recent: bool,
    linked: list[str],
) -> list[dict]:
    rows = conn.execute(
        text("""
        SELECT f.*, score.materiality, score.policy AS assessment_policy
        FROM discovery_read_facts f
        LEFT JOIN LATERAL (
            SELECT materiality, policy FROM discovery_read_assessments a
            WHERE a.event_id=f.event_id AND a.generation<=:g AND a.known_at<=:at
            ORDER BY a.generation DESC LIMIT 1
        ) score ON true
        WHERE generation<=:g AND citation_generation<=:g
          AND known_at<=:at AND observed_at<=:at AND published_at<=:at
          AND (NOT :export OR exportable)
          AND (
              (:exact AND ref=ANY(CAST(:refs AS text[])))
              OR (NOT :exact AND stance != 'reprint' AND (
                  (:recent AND known_at>=:start) OR event_id=ANY(CAST(:linked AS text[]))
              ))
          )
        ORDER BY known_at DESC,generation DESC,revision DESC,event_id,ref
        LIMIT 2001
    """),
        dict(
            g=gen,
            at=at,
            export=export,
            exact=bool(references),
            refs=references or [],
            start=start,
            recent=include_recent,
            linked=linked,
        ),
    ).mappings()
    return [dict(row) for row in rows]


def _event(row: dict) -> dict:
    return dict(
        id=row["event_id"],
        event=row["event"],
        issuer=row["issuer"],
        ticker=row["ticker"],
        aliases=row["aliases"] or [],
        attributes=row["attributes"],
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
        materiality=float(row["materiality"]) if row["materiality"] is not None else None,
        assessment_policy=row["assessment_policy"],
        current_warning="superseded" if row["superseded"] else None,
        withdrawn=row["validity"] == "withdrawn",
        eligible=not row["superseded"]
        and row["validity"] == "active"
        and row["stance"] == "support"
        and not conflicting_subject(
            row["excerpt"], row["issuer"], row["ticker"], row["aliases"] or []
        ),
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
        SELECT s.*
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
        *(str(row.get(k) or "").casefold() for k in ("ticker", "issuer")),
        *(alias.casefold() for alias in row.get("aliases", ())),
    }:
        return False
    return (not q.event_ids or row["id"] in q.event_ids or row["event"] in q.event_ids) and (
        not q.event_type or q.event_type == row["action"]
    )


def _cases(
    links: list,
    events: dict,
    q: Query,
    at: datetime,
    coverage: dict,
    revisions: dict,
    start: datetime,
    end: datetime,
) -> tuple[list, list, list, set]:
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
        scope.update(f["event"] for f in facts)
        refs = list(dict.fromkeys(ref for fact in facts for ref in fact["refs"]))
        if head.status == "suspended":
            if q.baseline and q.baseline <= head.known_at < (q.end or at):
                # Only a support replacement in this publication caused this suspension.
                # Owner reverts and later corrections must not inherit a guessed cause.
                causes = sorted(
                    (
                        event
                        for event_id, event in events.items()
                        if revisions[event_id][0] in ids
                        and revisions[event_id][1] == head.generation
                    ),
                    key=lambda event: event["id"],
                )
                # Explain the theme impact here. The issuer correction carries the passage.
                reason = "Recheck prior evidence."
                if causes:
                    reason = "A supporting disclosure changed."
                    if len(ids) == 3 and any(event["withdrawn"] for event in causes):
                        reason = "Fewer than three issuers still support the approved case."
                causal_refs = [ref for event in causes for ref in event["refs"]]
                receipt = list(dict.fromkeys(causal_refs + refs))
                if len(receipt) > 20:
                    # A full 20-witness theme still needs a reopenable withdrawal receipt.
                    reason += " Earlier support is abbreviated."
                corrections.append(
                    dict(
                        id=head.id,
                        title=f"{name} — suspended. {reason}",
                        refs=receipt[:20],
                    )
                )
            continue
        if head.locked or any(not fact["eligible"] for fact in facts):
            continue
        eligible = all(
            datetime.fromisoformat(f["published_at"]) >= at - timedelta(days=30) for f in facts
        )
        common = dict(
            revision=head.revision,
            theme=name,
            risk=head.risk,
            question=head.question,
            recency=head.known_at.isoformat(),
            eligible=eligible,
        )
        cohort = coverage["verified"]
        comparable = bool(cohort and cohort == coverage["comparable_14d"])
        weekly = [
            {
                f["issuer"]
                for f in facts
                if at - timedelta(days=7 * (week + 1))
                <= datetime.fromisoformat(f["recency"])
                < at - timedelta(days=7 * week)
            }
            for week in range(2)
        ]
        in_window = [
            fact for fact in facts if start <= datetime.fromisoformat(fact["recency"]) < end
        ]
        latest = max(in_window, key=lambda fact: (fact["recency"], fact["id"]), default=None)
        themes.append(
            dict(
                **common,
                id=head.id,
                title=name,
                refs=refs,
                independent_issuers=len({r.issuer for r in group}),
                material_change=True,
                progressions=None,
                weekly_change=len(weekly[0]) - len(weekly[1]) if comparable else None,
                weekly_issuers=[len(week) for week in weekly] if comparable else None,
                weekly_denominator=coverage["comparable_14d"],
                additions=sorted(weekly[0] - weekly[1]) if comparable else None,
                losses=sorted(weekly[1] - weekly[0]) if comparable else None,
                active_weeks=None,
                comparable=comparable,
                support=sorted(ids),
                **(
                    {
                        "latest_development": {
                            key: latest[key]
                            for key in ("ticker", "excerpt", "published_at", "recency", "refs")
                        }
                        if latest
                        else None
                    }
                    if q.target == "themes"
                    else {}
                ),
            )
        )
        disclosures = [
            (row, fact)
            for row, fact in zip(group, facts, strict=True)
            if row.disclosed and row.issuer == fact["issuer"] and row.role == fact["role"]
        ]
        for row, fact in disclosures:
            if fact not in scoped:
                continue
            path = None
            if eligible and cohort and coverage["covered_period"] == cohort:
                path = indirect_path(fact, [witness for _, witness in disclosures])
            companies.append(
                dict(
                    **common,
                    id=f"{head.id}.{row.issuer}",
                    issuer=row.issuer,
                    title=f"{fact['ticker']} — {fact['excerpt']}",
                    role=row.role,
                    publisher=fact["publisher"],
                    published_at=fact["published_at"],
                    observed_at=fact["observed_at"],
                    url=fact["url"],
                    untrusted=True,
                    industry=fact["industry"],
                    refs=fact["refs"],
                    claim=row.event_id,
                    developments=len(ids),
                    disclosed=row.disclosed,
                    indirect_path=path,
                    scale="commitment" if fact["action"] == "order" else "unknown",
                    materiality=fact["materiality"],
                )
            )
    return themes, companies, corrections, scope


def _industries(
    facts: list[dict], q: Query, roster: dict[str, dict[str, bool]]
) -> tuple[list, list, list[str]]:
    # Include checked issuers even when they reported no event. Never count a missing
    # assessment as zero or shrink the denominator to make a partial period rankable.
    if any((q.issuer, q.company, q.theme, q.role, q.event_ids, q.product, q.event_type)):
        raise ValueError("industry breadth needs an unfiltered denominator")
    items = []
    gaps = set()
    for name, members in roster.items():
        if q.industry and q.industry.casefold() != name.casefold():
            continue
        events = [f for f in facts if f["industry"] == name and f["issuer"] in members]
        if len(members) < 5 or not all(members.values()):
            gaps.add("insufficient_industry_coverage")
            continue
        if not events:
            continue
        if (
            any(e["materiality"] is None for e in events)
            or len({e["assessment_policy"] for e in events}) > 1
        ):
            gaps.add("insufficient_assessments")
            continue
        items.append(
            dict(
                id=name,
                title=name,
                checked=len(members),
                complete=True,
                eligible=True,
                material=len({f["issuer"] for f in events if f["materiality"] >= 2}),
                materiality=max(f["materiality"] for f in events),
                refs=list(dict.fromkeys(ref for f in events for ref in f["refs"])),
                assessment_policy=events[0]["assessment_policy"],
            )
        )
    return rank_research(items, "industries", q.rank_by), [], sorted(gaps)


def _select(
    conn: Connection,
    tool: str,
    q: Query,
    at: datetime,
    start: datetime,
    end: datetime,
    gen: int,
    export: bool,
    coverage: dict,
    industries: dict[str, dict[str, bool]],
) -> tuple[list, list, list[str]]:
    # Direct event queries need no theme join. Keep superseding revisions
    # through the pin, even when the requested historical window ends earlier.
    only_links = (
        tool == "get_themes"
        or (tool == "get_companies" and bool(q.theme))
        or (tool == "rank_research" and q.target in {"themes", "companies"})
    )
    need_links = only_links or q.theme or tool == "get_changes"
    links = _bound_links(conn, at, gen) if need_links and not q.references else []
    if len(links) > CAP:
        return [], [], ["bounded_scan"]
    facts = _facts(
        conn, gen, at, export, q.references, start, not only_links, [r.event_id for r in links]
    )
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
    revisions = {f["event_id"]: (f["previous"], f["generation"]) for f in facts}
    themes, companies, corrections, scope = _cases(
        links, events, q, at, coverage, revisions, start, end
    )
    history = [
        v for v in events.values() if _matches(v, q) and (not q.theme or v["event"] in scope)
    ]
    visible = [v for v in history if latest[v["event"]] == v]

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
                and (
                    q.mode != "contrary"
                    or r["action"] in {"withdrawal", "delay", "cancellation", "correction"}
                )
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
    if q.target == "industries":
        return _industries([f for f in visible if within(f) and f["eligible"]], q, industries)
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
        if tool == "get_changes" and q.baseline:
            start = q.baseline
        coverage, industries = _coverage(conn, pin["generation"], at, start, end)
        rows, corrections, gaps = _select(
            conn, tool, q, at, start, end, pin["generation"], export, coverage, industries
        )
        subject_status = {}
        if (
            tool == "get_companies"
            and not rows
            and not export
            and not q.theme
            and not q.references
            and (q.issuer or q.company)
            and _discovery_only(conn, pin["generation"], at, q.issuer or q.company)
        ):
            subject_status["subject_status"] = "discovery_only"
        if not coverage["screened"]:
            gaps.append("no_roster")
        if not q.references and (
            not coverage["verified"] or coverage["covered_period"] < coverage["verified"]
        ):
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
            **subject_status,
        )
    except (ValueError, InvalidToken, OverflowError):
        return {"status": "invalid", "items": [], "corrections": []}
