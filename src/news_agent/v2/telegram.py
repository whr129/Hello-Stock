"""Small read-only Telegram surface over the same pinned research views as Codex."""

import re
from urllib.parse import urlsplit

from news_agent.v2.ranking import REPORT_COMPANIES, REPORT_INDUSTRIES

RENDERER_VERSION = "industry-v2.1"
DAILY_RENDERER_VERSION = "daily-summary-v1"
COMMANDS = {"/changes", "/timeline", "/themes"}


def _plain_text(value: str, limit: int) -> str:
    # Keep links in the validated citation field, outside headlines and quoted text.
    text = " ".join(re.sub(r"(?:https?://|www\.)\S+", "", value, flags=re.I).split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def source_lines(evidence: list[dict], *, detailed: bool = False) -> list[str]:
    lines = []
    seen = set()
    for item in evidence[:10]:
        url = item.get("url")
        try:
            parsed = urlsplit(url or "")
        except ValueError:
            continue
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            continue
        if url in seen or len(url) > 2048:
            continue
        seen.add(url)
        label = parsed.hostname
        status = item.get("link_status", "unverified")
        citation = f"{label} · {item.get('published_at') or 'date unavailable'} · link {status}"
        if detailed and isinstance(item.get("excerpt"), str):
            excerpt = _plain_text(item["excerpt"], 350)
            if excerpt:
                citation += f"\n“{excerpt}”"
        lines.append(f"{citation}\n{url}")
        if len(lines) == 3:
            break
    return lines or ["Source link unavailable."]


def event_text(
    event: dict, *, detailed: bool = False, unchanged: bool = False, summary_only: bool = False
) -> str:
    evidence = event.get("evidence") or []
    headline = _plain_text(evidence[0].get("title") or "", 350) if evidence else ""
    headline = headline or "Event details unavailable"
    status = event.get("status", "unknown")
    revision = event.get("revision", 1)
    if replacement := event.get("superseded_by"):
        change = (
            f"Superseded by event {replacement['event_id']} revision {replacement['revision']} "
            f"({replacement['status']})"
        )
    elif status == "withdrawn":
        change = "Withdrawn"
    elif unchanged:
        change = "Unchanged"
    elif event.get("change") == "reprint":
        change = "Reprint"
    elif event.get("change") == "corroborated":
        change = "Additional reporting"
    else:
        change = "Corrected" if revision > 1 else "New"
    score = event.get("materiality")
    score_label = f"Materiality {score}/3" if score is not None else "Not assessed"
    if summary_only:
        return f"{change} · {headline}\n{score_label}"
    drivers = event.get("score_drivers")
    if isinstance(drivers, dict):
        driver_text = str(
            drivers.get("formula") or "Expected materiality from level probabilities."
        )
        if drivers.get("probabilities"):
            driver_text += " Probabilities: " + str(drivers["probabilities"])
    elif isinstance(drivers, list):
        driver_text = "; ".join(str(item) for item in drivers)[:400]
    else:
        driver_text = "Driver details unavailable."
    return (
        f"{change} · event {event.get('event_id')} revision {revision}\n"
        f"{headline}\n{event.get('known_at') or 'date unavailable'} · {score_label}\n"
        + (f"{driver_text}\n" if detailed else "")
        + "\n".join(source_lines(evidence, detailed=detailed))
    )


def coverage_text(envelope: dict) -> str:
    if envelope.get("status") in {"unavailable", "invalid_request"}:
        return "Research unavailable. No completed, accessible snapshot can answer this request."
    gaps = envelope.get("coverage_gaps") or []
    freshness = "STALE" if envelope.get("stale") else "Stored snapshot"
    gap_labels = {
        "no_completed_run": "No completed research snapshot",
        "missing_source": "Required source coverage is incomplete",
        "stale_source": "A required source is stale",
        "missing_approved_feed": "A required research feed is missing",
    }
    gaps = [gap_labels.get(str(gap), str(gap).replace("_", " ")) for gap in gaps]
    return (
        f"As of {envelope.get('as_of') or 'unavailable'} · {freshness}\n"
        f"Last source success: {envelope.get('last_source_success') or 'unavailable'}\n"
        + (
            "Coverage gaps: " + "; ".join(str(gap) for gap in gaps[:5])
            if gaps
            else "No recorded coverage gaps."
        )
    )


def _append_block(
    chunks: list[dict], text: str, event_id: int | None = None, *, merge: bool = False
) -> None:
    """Pack whole claims together. Split oversized claims before assigning references."""
    from news_agent.bot.handlers import TELEGRAM_SAFE_MESSAGE_LIMIT, split_telegram_message

    if merge and chunks and len(chunks[-1]["text"]) + 2 + len(text) <= TELEGRAM_SAFE_MESSAGE_LIMIT:
        chunks[-1]["text"] += "\n\n" + text
        if event_id is not None and event_id not in chunks[-1]["event_ids"]:
            chunks[-1]["event_ids"].append(event_id)
        return
    for part in split_telegram_message(text):
        chunks.append({"text": part, "event_ids": [] if event_id is None else [event_id]})


def render_changes(
    envelope: dict, *, baseline: dict | None = None, summary_only: bool = False
) -> dict:
    """Return exact, bounded chunks with the event IDs each chunk actually contains."""
    title = "Daily research summary" if summary_only else "Market research"
    header = title + "\n" + coverage_text(envelope)
    coverage = envelope.get("coverage") or {}
    if coverage.get("eligible") and coverage.get("issuer_feeds_matched") is not None:
        header += (
            f"\nResearch group · {coverage['issuer_feeds_matched']}/{coverage['eligible']} "
            "companies with current issuer feeds"
        )
    if envelope.get("status") in {"unavailable", "invalid_request"}:
        header += "\nA completed research view is unavailable. Coverage cannot be inferred."
        return {"text": header, "chunks": [{"text": header, "event_ids": []}], "context": {}}
    if baseline is None:
        header += "\nBaseline unavailable for a day-over-day comparison."
    elif (baseline.get("list_version"), baseline.get("score_version")) != (
        envelope.get("list_version"),
        envelope.get("score_version"),
    ):
        header += "\nBaseline unavailable: universe or scoring version changed."
        baseline = None
    else:
        header += f"\nCompared with delivered report as of {baseline.get('as_of')}."
    events = {item["event_id"]: item for item in envelope.get("events", [])}
    prior = {item.get("event_key"): item for item in (baseline or {}).get("events", [])}
    shown = set()
    featured = [row for row in envelope.get("items", []) if row.get("companies")]
    if (
        envelope.get("events_truncated")
        or envelope.get("next_offset")
        or len(featured) > REPORT_INDUSTRIES
    ):
        header += "\nShowing selected industries. Use /timeline for a specific ticker."
    chunks = []
    _append_block(chunks, header)
    for industry in featured[:REPORT_INDUSTRIES]:
        _append_block(
            chunks,
            f"{industry.get('industry', 'Industry unavailable')}\n"
            f"Coverage: {industry.get('checked', 0)}/{industry.get('eligible', '?')} checked",
            merge=summary_only,
        )
        for company in industry.get("companies", [])[:REPORT_COMPANIES]:
            lines = [f"{company.get('ticker', '?')} · {company.get('name', '')}"]
            event_id = next(iter(company.get("event_ids", [])), None)
            event = events.get(event_id)
            if event is None:
                lines.append("Event evidence unavailable in this page.")
                event_id = None
            else:
                previous = prior.get(event.get("event_key"))
                unchanged = previous is not None and previous["revision"] == event["revision"]
                if unchanged and previous.get("materiality") != event.get("materiality"):
                    lines.append(
                        f"Assessment changed: {previous.get('materiality')} → "
                        f"{event.get('materiality')} (missing values are unassessed)."
                    )
                lines.append(event_text(event, unchanged=unchanged, summary_only=summary_only))
                shown.add(event_id)
            _append_block(chunks, "\n".join(lines), event_id, merge=True)
    for event in list(events.values()):
        if event["event_id"] in shown:
            continue
        if (
            event.get("issuer_ids")
            and event.get("revision", 1) == 1
            and event.get("status") != "withdrawn"
        ):
            continue
        if len(chunks) >= 10:
            break
        _append_block(
            chunks,
            "Wider market event\n" + event_text(event, summary_only=summary_only),
            event["event_id"],
        )
    if not shown and len(chunks) == 1:
        chunks.append(
            {
                "text": "No reportable events in this view. Check the collection and "
                "coverage status above; silence does not establish a quiet market.",
                "event_ids": [],
            }
        )
    footer = (
        "Reply with ‘source <ticker>’ for the saved evidence."
        if summary_only
        else "Informational research, not investment advice."
    )
    _append_block(chunks, footer, merge=True)
    included = {eid for c in chunks for eid in c["event_ids"]}
    return {
        "text": "\n\n".join(chunk["text"] for chunk in chunks),
        "chunks": chunks,
        "context": {
            key: envelope.get(key) for key in ("run_id", "as_of", "list_version", "score_version")
        }
        | {
            "renderer_version": DAILY_RENDERER_VERSION if summary_only else RENDERER_VERSION,
            "revisions": {str(key): events[key]["revision"] for key in included},
            "tickers": {
                company["ticker"]: [eid for eid in company.get("event_ids", []) if eid in included]
                for industry in envelope.get("items", [])
                for company in industry.get("companies", [])
                if company.get("ticker")
            },
            "event_ids": sorted(included),
        },
    }


def theme_text(theme: dict) -> str:
    name = theme.get("name") or theme.get("theme_id")
    line = (
        f"{name} · {theme.get('current_events', '?')} events in 7 days "
        f"vs {theme.get('prior_events', '?')} in the prior 7"
    )
    if theme.get("coverage_gap"):
        line += " · incomplete coverage"
    for exposure in theme.get("inferred_exposure", [])[:3]:
        line += (
            f"\nInferred exposure · {exposure.get('issuer_id')} "
            f"({exposure.get('role') or 'role unavailable'})"
            f"\n{exposure.get('url') or 'Source link unavailable.'}"
        )
    return line


async def query_view(settings, factory, tool, args):
    from news_agent.v2.client import read_tool

    try:
        return await read_tool(settings, tool, args)
    except RuntimeError:
        from sqlalchemy.exc import SQLAlchemyError

        from news_agent.v2.reads import execute_read

        try:
            response = await execute_read(factory, tool, args)
        except (SQLAlchemyError, ValueError, TimeoutError):
            return {
                "status": "unavailable",
                "items": [],
                "coverage_gaps": ["Stored evidence unavailable for this request"],
                "stale": True,
            }
        response = dict(response)
        response["coverage_gaps"] = [
            *response.get("coverage_gaps", []),
            "MCP unavailable; using local stored evidence",
        ]
        return response


def _timeline_request(args: list[str]) -> tuple[list[str], int | None, int] | None:
    """A continuation is always for one ticker and its original run."""
    run_id, offset = None, 0
    if "--page" in args:
        if len(args) != 4 or args[1] != "--page" or any(
            not (s.isascii() and s.isdigit() and len(s) <= 10) for s in args[2:]
        ):
            return None
        run_id, offset = int(args[2]), int(args[3])
        if not 0 < run_id <= 2147483647 or not 0 <= offset <= 10000:
            return None
        args = args[:1]
    tickers = [arg.upper().lstrip("$") for arg in args]
    if not 1 <= len(tickers) <= 3 or any(not 1 <= len(t) <= 16 for t in tickers):
        return None
    return tickers, run_id, offset


async def handle_v2(update, context) -> bool:
    """Preserve administration and general chat while routing published research."""
    data = context.application.bot_data
    settings = data.get("settings")
    if not settings or not getattr(settings, "v2_telegram_enabled", False):
        return False
    message = update.message
    if message is None or update.effective_chat is None or update.effective_user is None:
        return False
    text = (message.text or "").strip()
    parts = text.split()
    command = parts[0].split("@")[0].lower() if parts else ""
    if getattr(settings, "v2_reports_enabled", False):
        aliases = {
            "/research": "/timeline" if len(parts) > 1 else "/changes",
            "/candidates": "/changes",
            "/signals": "/timeline",
            "/researchstatus": "/changes",
        }
        command = aliases.get(command, command)
    reply = getattr(message, "reply_to_message", None)
    followup = reply is not None and not command.startswith("/") and any(
        term in text.lower()
        for term in ("source", "article", "evidence", "why", "changed", "detail")
    )
    if command not in COMMANDS and not followup:
        return False
    from news_agent.bot.access import private_reader

    if not private_reader(settings, update.effective_chat, update.effective_user):
        await message.reply_text("V2 research is available only in the configured private chat.")
        return True
    factory = data["session_factory"]
    if command in COMMANDS:
        if command == "/timeline":
            request = _timeline_request(parts[1:])
            if request is None:
                await message.reply_text(
                    "Use /timeline MU (up to three tickers) or the exact page command shown."
                )
                return True
            tickers, pinned_run, offset = request
            for ticker in tickers:
                envelope = await query_view(
                    settings,
                    factory,
                    "get_company_timeline",
                    {
                        "ticker": ticker,
                        "limit": 5,
                        "newest_first": True,
                        "offset": offset,
                        **({"run_id": pinned_run} if pinned_run else {}),
                    },
                )
                pinned_run = pinned_run or envelope.get("run_id")
                text = (
                    coverage_text(envelope)
                    + "\n\n"
                    + "\n\n".join(event_text(event) for event in envelope.get("items", []))
                )
                if envelope.get("status") in {"unavailable", "invalid_request"}:
                    text += "\nCompany coverage cannot be inferred. Try again after publication."
                elif not envelope.get("items"):
                    text += "\nNo retained events for this ticker on the selected page."
                next_offset = envelope.get("next_offset")
                if next_offset is not None and pinned_run:
                    page = f"/timeline {ticker} --page {pinned_run} {next_offset}"
                    text += f"\n\nOlder events: {page}"
                text = ticker + "\n" + text
                await _reply_chunks(
                    message,
                    text,
                    evidence=[
                        row
                        for event in envelope.get("items", [])
                        for row in event.get("evidence", [])
                    ],
                )
        elif command == "/themes":
            archive = settings.theme_discovery_mode != "publish"
            enabled = getattr(settings, "v2_theme_reads_enabled", None)
            if enabled is None:
                enabled = not archive
            if enabled is not True:
                await message.reply_text("Published themes are not enabled yet.")
                return True
            envelope = await query_view(settings, factory, "get_themes", {"limit": 10})
            themes = envelope.get("items", [])
            if (
                envelope.get("status") != "ok"
                or not envelope.get("as_of")
                or (
                    archive
                    and any(
                        theme.get("status") not in {"emerging", "active", "cooling"}
                        for theme in themes
                    )
                )
            ):
                await message.reply_text(coverage_text({"status": "unavailable"}))
                return True
            text = ("V2 theme archive\n" if archive else "") + coverage_text(envelope)
            if themes:
                text += "\n\n" + "\n".join(theme_text(theme) for theme in themes)
            else:
                text += "\nNo approved themes are available in this snapshot."
            await _reply_chunks(message, text)
        else:
            envelope = await query_view(settings, factory, "get_market_changes", {"limit": 100})
            await _reply_chunks(
                message,
                render_changes(envelope)["text"],
                evidence=[
                    row
                    for event in envelope.get("events", [])
                    for row in event.get("evidence", [])
                ],
            )
        return True
    from news_agent.v2.references import lookup_reply

    reference = await lookup_reply(factory, update.effective_chat.id, reply.message_id)
    if not reference:
        await message.reply_text(
            "That message has no saved evidence reference. "
            "Use /changes or /timeline <ticker> to choose a stored item."
        )
        return True
    if reference.get("alert_id"):
        await _reply_chunks(message, reference.get("text") or "Saved alert evidence unavailable.")
        return True
    ids = reference.get("event_ids", [])
    if not ids or not reference.get("run_id"):
        await message.reply_text(
            "This report chunk contains no event claim. "
            "Reply to a company/event chunk for its sources."
        )
        return True
    if len(ids) > 1:
        tickers = reference.get("tickers", {})
        symbols = {word.upper().strip("$,.?!") for word in parts}
        ids = [eid for eid in ids if any(eid in tickers.get(t, []) for t in symbols)]
        if not ids:
            await message.reply_text("Reply with a ticker, for example ‘source MU’.")
            return True
    events = []
    envelope = {}
    for event_id in ids:
        revision = reference["revisions"].get(str(event_id))
        if revision is None:
            continue
        envelope = await query_view(
            settings,
            factory,
            "get_event_evidence",
            {"run_id": reference["run_id"], "event_id": event_id, "revision": revision},
        )
        if envelope.get("event"):
            events.append({**envelope["event"], "evidence": envelope["items"]})
    response = (
        coverage_text(envelope) + "\n\n"
        + "\n\n".join(event_text(e, detailed=True) for e in events)
    )
    if "changed" in text.lower() and events:
        latest = await query_view(settings, factory, "get_market_changes", {"limit": 100})
        latest_events = {event.get("event_key"): event for event in latest.get("events", [])}
        response += "\n\nLatest completed view: " + str(latest.get("as_of") or "unavailable")
        for original in events:
            current = latest_events.get(original.get("event_key"))
            if current is None:
                response += "\nCurrent event coverage unavailable; no replacement inferred."
            elif current.get("revision") == original.get("revision"):
                response += "\nNo newer revision in the current completed view."
            else:
                response += "\n\n" + event_text(current)
    if not events:
        response += "\nOriginal event evidence unavailable; no newer story was substituted."
    await _reply_chunks(
        message, response, evidence=[row for event in events for row in event.get("evidence", [])]
    )
    return True


async def _reply_chunks(message, text, *, evidence=None):
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    from news_agent.bot.handlers import split_telegram_message

    for chunk in split_telegram_message(text):
        lines = set(chunk.splitlines())
        visible = [row for row in evidence or [] if row.get("url") in lines]
        urls = [
            line.rsplit("\n", 1)[-1]
            for line in source_lines(visible)
            if "\nhttps://" in line or "\nhttp://" in line
        ]
        if urls:
            markup = InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton(f"Source {index}", url=url)]
                    for index, url in enumerate(urls, 1)
                ]
            )
            await message.reply_text(chunk, reply_markup=markup)
        else:
            await message.reply_text(chunk)
