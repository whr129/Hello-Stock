"""Private discovery previews. The host never runs model-provided tool calls or sends."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from news_agent.agent.guardrails import contains_financial_advice_terms

from .selection import Choice
from .skills import Skill, load_skill, period

type Row = dict[str, Any]
type Read = Callable[[str, Row], Awaitable[Row]]
type Selector = Callable[[list[Row], int], Awaitable[Choice | str]]
_BRIEFS = {
    "daily-research": ("companies", "research_priority", 2),
    "weekly-review": ("themes", "momentum", 5),
}


class ReportDateError(ValueError):
    """A calendar error safe to display in chat."""


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    skill: str
    start: AwareDatetime
    end: AwareDatetime
    as_of: AwareDatetime | None = None
    trigger: Literal["scheduled", "requested", "preview"] = "requested"
    baseline: AwareDatetime | None = None
    subject: str | None = Field(default=None, min_length=1, max_length=128)
    references: tuple[str, ...] = Field(default=(), max_length=20)

    @model_validator(mode="after")
    def valid_scope(self) -> ReportRequest:
        start, end = self.start.astimezone(UTC), self.end.astimezone(UTC)
        if not timedelta() < end - start <= timedelta(days=366):
            raise ValueError("Invalid report period")
        if self.as_of and self.as_of.astimezone(UTC) < end:
            raise ValueError("Period ends after cutoff")
        if self.baseline and self.baseline.astimezone(UTC) >= end:
            raise ValueError("Invalid baseline")
        if self.trigger == "scheduled" and self.skill not in _BRIEFS:
            raise ValueError("Only daily and weekly skills support schedules")
        if self.references and (self.skill != "research-followup" or self.baseline):
            raise ValueError("Exact references require an unambiguous follow-up")
        if self.skill in _BRIEFS and self.subject:
            raise ValueError("Daily and weekly reports cover the whole eligible scope")
        return self


def route_request(
    text: str,
    now: datetime,
    *,
    zone: str = "America/New_York",
    reply: ReportRequest | None = None,
    baseline: datetime | None = None,
) -> ReportRequest | None:
    """Route only with replies verified against a confirmed private message.

    Return None for unrelated commands and requests so the normal agent can handle them.
    """
    if reply is not None:
        if reply.skill != "research-followup" or reply.trigger != "requested":
            raise ValueError("Unverified skill for a saved reply")
        return reply
    phrase = " ".join(text.strip().rstrip("?").split())
    if len(phrase) > 256 or re.search(r"\b(buy|sell|trade|web|online|browse)\b", phrase, re.I):
        return None
    phrase = re.sub(r"^(/\w+)@[A-Za-z0-9_]+(?=\s|$)", r"\1", phrase)
    if not re.match(
        r"^(?:/(?:research|changes|weekly|themes?|company|timeline|signals)\b|"
        r"(?:daily research|weekly review|emerging themes|research(?: company| theme)?|"
        r"what (?:changed|happened with|happened to))\b)",
        phrase,
        re.I,
    ):
        return None
    if re.match(r"what happened (?:to|with) ", phrase, re.I):
        # Leave general questions in chat. Explicit /company handles longer names.
        named = phrase.split(maxsplit=3)[-1].split()[0].lstrip("$")
        if not named[:1].isupper() and not re.fullmatch(r"[a-z]{1,5}", named):
            return None
        if named.lower() in {"the", "my", "his", "her", "our", "their", "this", "that"}:
            return None
    if now.utcoffset() is None:
        raise ValueError("Need an aware cutoff")
    local = now.astimezone(ZoneInfo(zone))
    cutoff, historical, week = local, False, False
    dated = re.search(r" (?:as of |on )?(\d{4}-\d{1,2}-\d{1,2})$", phrase, re.I)
    relative = re.search(r" (?:as of |on )?(today|yesterday|last week)$", phrase, re.I)
    if dated:
        value = dated[1]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ReportDateError("Use a date in YYYY-MM-DD format.")
        try:
            day = datetime.fromisoformat(value).replace(tzinfo=local.tzinfo)
        except ValueError:
            raise ReportDateError(
                f"{value} is not a valid calendar date. Use YYYY-MM-DD."
            ) from None
        if day.date() > local.date():
            raise ReportDateError("Research cutoff cannot be in the future.")
        cutoff = min(local, day + timedelta(days=1) - timedelta(microseconds=1))
        historical = day.date() < local.date()
        phrase = phrase[: dated.start()]
    elif relative:
        week = relative[1].lower() == "last week"
        days = local.weekday() + 1 if week else int(relative[1].lower() != "today")
        day = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days)
        cutoff = min(local, day + timedelta(days=1) - timedelta(microseconds=1))
        historical = days > 0
        phrase = phrase[: relative.start()]
    # Reject dates and periods we cannot pin instead of treating them as a subject.
    if re.search(
        r"\d{4}[-/]\d|\d{1,2}/\d{1,2}|\b(?:yesterday|tomorrow|"
        r"(?:last|past|next|previous) (?:\d+ )?(?:days?|weeks?|months?|years?)|"
        r"as of|since(?! my last (?:review|report)$)|this (?:month|year)|"
        r"on \d|in \d{4}|may \d|"
        r"january|february|march|april|june|july|august|september|october|november|december)\b",
        phrase,
        re.I,
    ):
        raise ReportDateError("Use a single date in YYYY-MM-DD format, yesterday or last week.")
    routes = (
        ("daily-research", r"/(?:research|changes)|daily research|what changed(?: today)?"),
        ("weekly-review", r"/weekly|weekly review|what changed this week"),
        ("theme-research", r"(?:/themes?|emerging themes|research theme)(?: (.+))?"),
        (
            "company-research",
            r"(?:/(?:research|company|timeline|signals)|research(?: company)?|"
            r"what happened (?:with|to)) (.+)",
        ),
        ("research-followup", r"what changed since my last (?:review|report)"),
    )
    for skill, pattern in routes:
        match = re.fullmatch(pattern, phrase, re.I)
        if match:
            if week and skill == "daily-research":
                skill = "weekly-review"
            if (dated or relative) and skill == "research-followup":
                raise ValueError("Choose either an earlier date or your last report")
            subject = match.group(1) if match.lastindex else None
            if (
                skill == "company-research"
                and subject
                and re.fullmatch(r"\$?[A-Z]{1,5}(?:[, ]+(?:and )?\$?[A-Z]{1,5})+", subject)
            ):
                raise ValueError("Choose a single company")
            if subject and re.search(r"\b(?:today|this week|this month|now)\b", subject, re.I):
                raise ValueError("Use the company or theme name followed by a date if needed")
            start, end = period(skill, cutoff, zone)
            if skill not in _BRIEFS:
                start = end.astimezone(UTC) - timedelta(days=30)
            return ReportRequest(
                skill=skill,
                start=start,
                end=end,
                as_of=cutoff if historical else None,
                subject=subject,
                baseline=baseline if skill == "research-followup" else None,
            )
    return None


@dataclass(frozen=True)
class Report:
    """Transient result for the host. Persist selected items only, never traces or shortlist."""

    status: str
    text: str
    skill_digest: str
    calls: list[Row]
    items: list[Row] = field(default_factory=list)
    corrections: list[Row] = field(default_factory=list)
    shortlist: tuple[str, ...] = ()
    policy: str = "B"
    fallback: str | None = None
    omission: str | None = None
    no_roster: bool = False
    ranking_note: str = ""
    selection_note: str = ""


class _Gap(Exception):
    def __init__(self, status: str, explanation: str = ""):
        super().__init__(status)
        self.explanation = explanation


_OFFLINE = "The research service is temporarily unavailable. Retry later or check /status."


class _Session:
    def __init__(self, request: ReportRequest, skill: Skill, read: Read, local: Read | None):
        self.read = read
        self.local = local
        self.skill = skill
        self.pin: str | None = None
        self.coverage: str | None = None
        self.no_roster = False
        self.live_daily = (
            request.skill == "daily-research"
            and request.trigger == "requested"
            and request.as_of is None
            and request.baseline is None
            and request.start.date() == request.end.date()
        )
        self.ranking_note = ""
        self.calls: list[Row] = []
        self.usage = 0
        start = (
            request.baseline
            if request.trigger == "scheduled" and request.baseline
            else request.start
        )
        if request.end.astimezone(UTC) - start.astimezone(UTC) > timedelta(days=366):
            raise ValueError("incompatible prior report")
        self.period = {
            key: dt.astimezone(UTC).isoformat()
            for key, dt in (
                ("start", start),
                ("end", request.end),
                ("as_of", request.as_of or request.end),
            )
        }

    async def call(self, tool: str, **params: Any) -> Row:
        if tool not in self.skill.tools:
            raise _Gap("denied")
        args = self.period | params
        if self.pin:
            args["read_pin"] = self.pin
        reader = self.read
        while True:
            if len(self.calls) >= 5:
                raise _Gap("partial")
            trace = {"tool": tool, "args": args, "status": "unavailable", "refs": [], "pin": None}
            self.calls.append(trace)
            try:
                data = await reader(tool, dict(args))
                break
            except ConnectionRefusedError:
                if self.local is None or reader is self.local:
                    raise _Gap("unavailable", _OFFLINE) from None
                trace["status"] = "connection_refused"
                self.read = reader = self.local

        self.usage += len(json.dumps(data, allow_nan=False).encode())
        if self.usage > 262_144:
            raise _Gap("partial")
        status = data.get("status")
        if (
            status == "partial"
            and data.get("gaps") in (["no_roster"], ["no_roster", "incomplete_coverage"])
            and not data.get("corrections")
            and data.get("corrections_complete", True) is True
            and not data.get("items")
            and not data.get("next_cursor")
        ):
            self.no_roster = True
        # An unrelated gap cannot hide a correction or a scoped roster explanation.
        partial_read = (
            status == "partial"
            and data.get("gaps") == ["incomplete_coverage"]
            and (
                tool == "get_changes"
                or (
                    tool == "get_companies"
                    and params.get("issuer")
                    and data.get("subject_status") == "discovery_only"
                    and data.get("items") == []
                    and not data.get("corrections")
                    and not data.get("next_cursor")
                )
            )
        )
        if status not in {"ok", "complete"} and not partial_read:
            trace["status"] = (
                status
                if status in {"denied", "invalid", "stale", "partial", "unavailable"}
                else "unavailable"
            )
            offline = status == "unavailable" and not data.get("gaps")
            raise _Gap(trace["status"], _OFFLINE if offline else "")
        pin = data["read_pin"]
        if not isinstance(pin, str) or not pin or (self.pin and pin != self.pin):
            raise _Gap("unavailable")
        self.pin = pin
        coverage = data.get("coverage")
        if coverage is not None:
            screened, verified, checked = (coverage[k] for k in ("screened", "verified", "checked"))
            if not (
                all(type(n) is int for n in (screened, verified, checked))
                and 0 <= checked <= verified <= screened
            ):
                raise _Gap("unavailable")
            self.coverage = f"{checked}/{verified} verified issuers checked · {screened} screened"
        rows = data["items"] + data.get("corrections", [])
        if len(rows) > 40 or any(not isinstance(row, dict) for row in rows):
            raise _Gap("unavailable")
        refs = [
            ref
            for row in rows
            for ref in (
                *row.get("refs", []),
                *((row.get("indirect_path") or {}).get("demand") or {}).get("refs", []),
            )
        ]
        refs = list(dict.fromkeys(refs))
        trace.update(status="partial" if partial_read else "complete", pin=pin, refs=refs)
        return data

    async def pages(self, tool: str, **args: Any):
        cursor = None
        partial = False
        while True:
            data = await self.call(tool, **args, **({"cursor": cursor} if cursor else {}))
            yield data
            partial |= data.get("status") == "partial"
            cursor = data.get("next_cursor")
            # Preserve corrections through the original cutoff, even during polling lag.
            if partial and (not cursor or data.get("corrections_complete") is not False):
                if not cursor and self.live_daily and data.get("corrections_complete") is True:
                    self._limit_ranking(data.get("coverage") or {})
                    break
                raise _Gap("partial")
            if not cursor:
                break

    def _limit_ranking(self, coverage: Row) -> None:
        # MCP rechecks the entire shorter period on the same pin before returning any rank.
        try:
            through = datetime.fromisoformat(coverage["covered_through"])
            end = datetime.fromisoformat(self.period["end"])
            if (
                coverage["checked"] == coverage["verified"] > 0
                and coverage["outages"] == 0
                and datetime.fromisoformat(self.period["start"]) < through < end
                and end - through <= timedelta(minutes=15)
            ):
                through = through.astimezone(UTC)
                self.period["end"] = through.isoformat()
                self.ranking_note = f"Ranking through {through:%H:%M UTC}. Later coverage pending."
                return
        except (KeyError, TypeError, ValueError, OverflowError):
            pass
        raise _Gap("partial")


def _card(item: Row, *, brief: ReportRequest | None = None, citation: bool = False) -> Row:
    # Pass only renderable, authorized fields to the private report holder.
    refs = item["refs"]
    if not isinstance(refs, list) or not refs or not all(type(r) is str and r for r in refs):
        raise _Gap("unavailable")
    card = {
        "id": item["id"],
        "title": (item.get("excerpt") if citation else None)
        or item.get("title")
        or item.get("excerpt"),
        "risk": item.get("risk", ""),
        "question": item.get("question", ""),
    }
    if not all(type(text) is str for text in card.values()) or not card["title"] or not card["id"]:
        raise _Gap("unavailable")
    if brief and not (card["risk"] and card["question"]):
        raise _Gap("partial")
    if any(contains_financial_advice_terms(text) for text in card.values()):
        raise _Gap("unavailable")
    warning = item.get("current_warning")
    if warning is not None:
        if warning not in ("superseded", "withdrawn"):
            raise _Gap("unavailable")
        card["current_warning"] = warning
    if item.get("withdrawn"):
        card["withdrawn"] = True
        if item.get("action") == "withdrawal":
            card["withdrawal_notice"] = True
    if citation:
        url = item.get("url")
        parsed = urlsplit(url) if isinstance(url, str) else None
        if not (
            parsed
            and parsed.scheme == "https"
            and parsed.hostname
            and not parsed.username
            and not parsed.password
            and not re.search(r"\s", url)
        ):
            url = None
        card["source"] = " · ".join(
            [
                item.get("publisher") or "Publisher unavailable",
                item.get("published_at") or "Date unavailable",
                url + " (unverified)" if url else "Link unavailable",
            ]
        )
    elif brief:
        issuer = item.get("publisher") or item.get("issuer")
        count = item.get("independent_issuers")
        if issuer:
            card["source"] = " · ".join(filter(None, [issuer, item.get("published_at")]))
        elif type(count) is int and count > 0:
            card["source"] = f"{count} independent issuers"
            if item.get("comparable") is False:
                card["source"] += " · Weekly comparison unavailable"
            latest = item.get("latest_development")
            if brief.skill == "weekly-review" and latest:
                published = datetime.fromisoformat(latest["published_at"])
                known = datetime.fromisoformat(latest["recency"])
                start = (
                    brief.baseline
                    if brief.trigger == "scheduled" and brief.baseline
                    else brief.start
                )
                if not (
                    published <= known < brief.end
                    and start <= known
                    and isinstance(latest["refs"], list)
                    and latest["refs"]
                    and set(latest["refs"]) <= set(refs)
                    and re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", latest["ticker"])
                    and isinstance(latest["excerpt"], str)
                    and latest["excerpt"].strip()
                ):
                    raise _Gap("unavailable")
                card["source"] += (
                    f"\nLatest supporting disclosure · {latest['ticker']} · "
                    f"{published.astimezone(UTC):%Y-%m-%d} UTC — {latest['excerpt']}"
                )
                review_day = (brief.end - timedelta(microseconds=1)).date()
                if known.astimezone(brief.end.tzinfo).date() < review_day:
                    card["source"] += f"\nNo new support for this case on {review_day}."
    path = item.get("indirect_path")
    if path and not citation:
        demand, own = path["demand"], path["supplier"]
        if (
            path["basis"] != "inferred"
            or own["issuer"] != item["issuer"]
            or own["refs"] != refs
            or demand["issuer"] == item["issuer"]
            or not demand["refs"]
            or not all(type(ref) is str and ref for ref in demand["refs"])
        ):
            raise _Gap("unavailable")
        activity = {
            "purchase": "reported order placement",
            "shipment": "reported shipment activity",
        }[demand["activity"]]
        refs = [*refs, *demand["refs"]]
        card["source"] = (
            f"Inferred supplier exposure · {demand['ticker']} {activity} for the same product "
            f"and period · {demand['publisher']} {demand['published_at']} · "
            f"{own['publisher']} {own['published_at']}"
        )
        card["risk"] = path["risk"]
        card["question"] = path["question"]
        if any(contains_financial_advice_terms(card[k]) for k in ("risk", "question")):
            raise _Gap("unavailable")
    if "source" in card and contains_financial_advice_terms(card["source"]):
        raise _Gap("unavailable")
    return {**card, "refs": list(refs)}


async def _brief(
    session: _Session, request: ReportRequest, repeats: frozenset[str], corrections: list[Row]
) -> tuple[list[Row], list[Row]]:
    baseline = (request.baseline or request.start).astimezone(UTC).isoformat()
    async for data in session.pages("get_changes", mode="corrections", baseline=baseline):
        corrections.extend(_card(row) for row in data["corrections"])
        if not data.get("next_cursor") and data.get("corrections_complete") is not True:
            raise _Gap("partial")

    target, policy, _ = _BRIEFS[request.skill]
    seen = set(repeats)
    result, signals = [], []
    async for data in session.pages("rank_research", target=target, rank_by=policy, limit=10):
        for row in data["items"]:
            if row.get("eligible") is not True or row.get("withdrawn") or row.get("suspended"):
                continue
            keys = {row["id"], *row["refs"]}
            if keys & seen:
                continue
            result.append(_card(row, brief=request))
            signals.append(
                {
                    key: row[key]
                    for key in (
                        "theme",
                        "industry",
                        "role",
                        "scale",
                        "materiality",
                        "developments",
                        "independent_issuers",
                        "progressions",
                        "weekly_change",
                        "weekly_issuers",
                        "weekly_denominator",
                        "comparable",
                        "active_weeks",
                        "recency",
                    )
                    if row.get(key) is not None
                }
            )
            seen.update(keys)
            if len(result) == 10:
                return result, signals
    return result, signals


async def _lookup(session: _Session, req: ReportRequest, corrections: list[Row]) -> list[Row]:
    if req.skill == "research-followup":
        if req.references:
            data = await session.call(
                "search_evidence",
                mode="exact",
                references=list(req.references),
                limit=len(req.references),
            )
            if (
                data.get("corrections")
                or data.get("next_cursor")
                or {ref for row in data["items"] for ref in row["refs"]} != set(req.references)
            ):
                raise _Gap("unavailable")
            return [_card(x, citation=True) for x in data["items"]]
        if not req.baseline:
            raise _Gap("clarify")
        changes = []
        async for data in session.pages(
            "get_changes", baseline=req.baseline.astimezone(UTC).isoformat(), limit=20
        ):
            corrections.extend(_card(x) for x in data.get("corrections", []))
            changes.extend(_card(x) for x in data["items"])
            if not data.get("next_cursor") and data.get("corrections_complete") is False:
                raise _Gap("partial")
        return changes

    if req.skill == "company-research":
        if not req.subject:
            raise _Gap("clarify")
        result = await session.call("get_companies", issuer=req.subject)
        if not result["items"] and result.get("subject_status") == "discovery_only":
            raise _Gap(
                "unavailable",
                "Tracked for discovery only. No verified company research at this cutoff. "
                "Try /discovery for unverified leads.",
            )
        if len(result["items"]) != 1:
            raise _Gap("clarify" if result["items"] else "unavailable")
        details = await session.call("get_timeline", company=req.subject)
    elif req.subject:
        result = await session.call("get_themes", name=req.subject)
        if len(result["items"]) != 1:
            raise _Gap("clarify" if result["items"] else "unavailable")
        details = await session.call("get_companies", theme=result["items"][0]["id"])
    else:
        result = await session.call("rank_research", target="themes", rank_by="momentum", limit=5)
        return [_card(row) for row in result["items"]]
    if details.get("next_cursor"):
        raise _Gap("partial")
    if req.skill == "company-research":
        # Both tools return the latest disclosure. Number each revision only once.
        revisions = {}
        for row in result["items"] + details["items"]:
            key = row["id"], row.get("revision")
            if revisions.setdefault(key, row) != row:
                raise _Gap("unavailable")
        cards = []
        for row in revisions.values():
            card = _card(row)
            if (
                re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", row.get("ticker") or "")
                and re.fullmatch(r"[a-zA-Z][a-zA-Z &/_-]{0,48}", row.get("role") or "")
                and not contains_financial_advice_terms(row["role"])
            ):
                card["title"] = f"{row['ticker']} · {row['role']} · {card['title']}"
            cards.append(card)
        return cards
    return [_card(row) for row in result["items"] + details["items"]]


async def _weekly_support(session: _Session, cards: list[Row]) -> list[Row]:
    """Resolve every weekly citation in one batch under the original read pin."""
    refs = list(dict.fromkeys(ref for card in cards for ref in card["refs"]))
    data = await session.call("search_evidence", mode="exact", references=refs, limit=len(refs))
    if data.get("corrections") or data.get("next_cursor") or len(data["items"]) != len(refs):
        raise _Gap("partial")
    sources = {}
    for ref, row in zip(refs, data["items"], strict=True):
        if (
            row.get("eligible") is not True
            or row.get("refs") != [ref]
            or row.get("current_warning")
        ):
            raise _Gap("partial")
        sources[ref] = {key: row[key] for key in ("ticker", "excerpt", "published_at")}
    return [{"support": [sources[ref] for ref in card["refs"]]} for card in cards]


async def _choose(
    selector: Selector, cards: list[Row], signals: list[Row], corrections: list[Row], limit: int
) -> Row:
    """Bind compact model choices to exact frozen cards. Corrections never leave the host."""
    try:
        rows = [
            dict(card, refs=list(card["refs"]), signals=metrics)
            for card, metrics in zip(cards, signals, strict=True)
        ]
        async with asyncio.timeout(18):
            choice = await selector(rows, limit)
        if isinstance(choice, str):
            return {"error": choice}
        indices = [*choice.positions]
        if choice.omission is not None:
            indices.append(choice.omission)
        if any(i < 1 or i > len(cards) for i in indices):
            return {"error": "invalid_selection"}
        return {
            "items": [cards[i - 1] for i in choice.positions],
            "reason": choice.reason,
            "omission": cards[choice.omission - 1]["id"] if choice.omission else None,
            "corrections": [row["id"] for row in corrections],
        }
    except TimeoutError:
        return {"error": "timeout"}
    except Exception:
        return {"error": "selector_unavailable"}


def _selection(
    candidates: list[Row], count: int, corrections: list[Row], recorded: Row | None
) -> tuple[list[Row], str | None, str | None]:
    """Validate exact host-owned cards for both recorded and live selections."""
    standard = candidates[:count]
    if recorded is None:
        return standard, None, None
    if not isinstance(recorded, dict):
        return standard, "invalid_selection", None
    if recorded.get("error") in (
        "missing_model",
        "selector_unavailable",
        "invalid_packet",
        "invalid_pricing",
        "ledger_unavailable",
        "budget",
        "timeout",
        "refused",
        "denied",
        "unknown",
        "invalid_response",
        "limit",
        "required_only",
        "duplicate",
        "unreconciled",
        "disabled",
        "stale",
        "call_limit",
    ):
        return standard, recorded["error"], None
    try:
        if recorded.keys() != {"items", "corrections", "omission", "reason"}:
            raise ValueError
        if recorded["corrections"] != [row["id"] for row in corrections]:
            raise ValueError
        selected = recorded["items"]
        if not isinstance(selected, list) or len(selected) > count:
            raise ValueError
        if any(row not in candidates for row in selected):
            raise ValueError
        if len({r["id"] for r in selected}) != len(selected):
            raise ValueError
        omitted = next((row["id"] for row in candidates if row not in selected), None)
        if recorded["omission"] != omitted:
            raise ValueError
        reason = recorded["reason"]
        if selected != standard and reason not in ("risk", "exposure", "uncertainty"):
            raise ValueError
        return selected, None, reason if selected != standard else None
    except (ValueError, KeyError, TypeError):
        return standard, "invalid_selection", None


def _headline(row: Row) -> str:
    if row.get("withdrawal_notice") and not row.get("current_warning"):
        return f"Withdrawal notice — {row['title']}"
    warnings = []
    if row.get("current_warning") == "superseded":
        warnings.append("superseded")
    if row.get("withdrawn") or row.get("current_warning") == "withdrawn":
        warnings.append("withdrawn")
    if warnings:
        return f"Historical evidence ({', '.join(warnings)}) — {row['title']}"
    return row["title"]


def _render(
    items: list[Row], corrections: list[Row], status: str, first: bool, context: str = ""
) -> str:
    lines = [f"Correction — {_headline(r)}" for r in corrections]
    if context:
        lines.append(context)
    if first:
        lines.append("First view. No earlier compatible report.")
    if status == "clarify":
        lines.append("Which company, previous item or comparison date should I use?")
    elif status != "complete":
        lines.append(f"Review {status}. No routine selection.")
    elif not items and not corrections:
        lines.append("No qualifying items in the covered period.")
    for row in items:
        lines.append(_headline(row))
        if row["risk"]:
            lines.append("Risk — " + row["risk"])
        if row["question"]:
            lines.append("Investigate — " + row["question"])
        if row.get("source"):
            lines.append(row["source"])
    return "\n".join(lines)


async def run_report(
    request: ReportRequest,
    read: Read,
    *,
    repeats: frozenset[str] = frozenset(),
    local: Read | None = None,
    recorded_c: Row | None = None,
    select_c: Selector | None = None,
) -> Report:
    """Freeze B first. A recorded replay never invokes the live selector."""
    skill = load_skill(request.skill)
    session = _Session(request, skill, read, local)
    corrections: list[Row] = []
    brief = request.skill in _BRIEFS
    first = brief and request.baseline is None
    try:
        async with asyncio.timeout(15):
            if brief:
                original_period = session.period.copy()
                candidates, signals = await _brief(session, request, repeats, corrections)
            else:
                candidates = await _lookup(session, request, corrections)
        if brief and candidates and select_c is not None and recorded_c is None:
            weekly = request.skill == "weekly-review"
            if 2 * len(session.calls) + int(weekly) > 5 or (
                weekly and sum(len(card["refs"]) for card in candidates) > 20
            ):
                recorded_c = {"error": "call_limit"}
            else:
                enriched = signals
                if weekly:
                    async with asyncio.timeout(8):
                        evidence = await _weekly_support(session, candidates)
                    enriched = [a | b for a, b in zip(signals, evidence, strict=True)]
                recorded_c = await _choose(
                    select_c, candidates, enriched, corrections, _BRIEFS[request.skill][2]
                )
                # Recheck the same pin after I/O, including timeout or refusal. Never
                # render a cached B fallback if display rights or support changed.
                previous = corrections
                corrections = []
                session.period = original_period
                async with asyncio.timeout(15):
                    refreshed = await _brief(session, request, repeats, corrections)
                if refreshed != (candidates, signals) or previous != corrections:
                    raise _Gap("partial")
    except Exception as exc:
        # A denied, invalid or ambiguous result cannot use another model or reader.
        status = str(exc) if isinstance(exc, _Gap) else "unavailable"
        if status != "partial":
            corrections = []
        text = _render([], corrections, status, first)
        if status == "unavailable":
            text = (exc.explanation if isinstance(exc, _Gap) else "") or (
                "The requested evidence is unavailable. No other source was substituted."
            )
        return Report(
            status,
            text,
            skill.digest,
            session.calls,
            corrections=corrections,
            no_roster=session.no_roster,
        )

    limit = _BRIEFS[request.skill][2] if brief else len(candidates)
    items, fallback, reason = _selection(
        candidates, limit, corrections, recorded_c if brief else None
    )
    context = ""
    if brief:
        context = "As of " + session.period["as_of"].replace("+00:00", "Z")
        if session.ranking_note:
            context += " · " + session.ranking_note
        if session.coverage:
            context += " · " + session.coverage
    text = _render(items, corrections, "complete", first, context)
    selection_note = ""
    if reason:
        selection_note = f"Selection changed after reviewing {reason}."
    if select_c and recorded_c and not fallback:
        selection_note = {
            "exposure": "Agent selection based on the strength of business exposure.",
            "risk": "Agent selection based on risks worth investigating.",
            "uncertainty": "Agent selection based on unresolved questions.",
            None: "The agent kept the original ranking.",
        }[reason]
    if selection_note:
        text += "\n" + selection_note
    return Report(
        status="complete",
        text=text,
        skill_digest=skill.digest,
        calls=session.calls,
        items=items,
        corrections=corrections,
        shortlist=tuple(r["id"] for r in candidates),
        policy="C" if brief and recorded_c is not None and not fallback else "B",
        fallback=fallback,
        omission=next((row["id"] for row in candidates if row not in items), None),
        ranking_note=session.ranking_note,
        selection_note=selection_note,
    )
