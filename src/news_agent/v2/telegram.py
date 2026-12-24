"""Small read-only Telegram surface over the same pinned research views as Codex."""

from urllib.parse import urlsplit

RENDERER_VERSION = "industry-v2"
COMMANDS = {"/changes", "/timeline", "/themes"}


def source_lines(evidence: list[dict]) -> list[str]:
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
        lines.append(
            f"{label} · {item.get('published_at') or 'date unavailable'} · link {status}\n{url}"
        )
        if len(lines) == 3:
            break
    return lines or ["Source link unavailable."]


def event_text(event: dict, *, detailed: bool = False) -> str:
    evidence = event.get("evidence") or []
    headline = (
        evidence[0].get("title", "Event details unavailable")
        if evidence
        else ("Event details unavailable")
    )
    status = event.get("status", "unknown")
    revision = event.get("revision", 1)
    if status == "withdrawn":
        change = "Withdrawn"
    elif event.get("change") == "corroborated":
        change = "Additional reporting"
    else:
        change = "Corrected" if revision > 1 else "New"
    score = event.get("materiality")
    score_label = f"Materiality {score}/3" if score is not None else "Not assessed"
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
        f"{headline[:350]}\n{event.get('known_at') or 'date unavailable'} · {score_label}\n"
        + (f"{driver_text}\n" if detailed else "")
        + "\n".join(source_lines(evidence))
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


def render_changes(envelope: dict, *, baseline: dict | None = None) -> dict:
    """Return exact, bounded chunks with the event IDs each chunk actually contains."""
    header = "Market research\n" + coverage_text(envelope)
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
    chunks = [{"text": header, "event_ids": []}]
    events = {item["event_id"]: item for item in envelope.get("events", [])}
    prior = {item.get("event_key"): item for item in (baseline or {}).get("events", [])}
    shown = set()
    featured = [row for row in envelope.get("items", []) if row.get("companies")]
    if envelope.get("events_truncated") or envelope.get("next_offset") or len(featured) > 5:
        chunks[0]["text"] += "\nShowing selected industries. Use /timeline for a specific ticker."
    for industry in featured[:5]:
        lines = [
            str(industry.get("industry", "Industry unavailable")),
            f"Coverage: {industry.get('checked', 0)}/{industry.get('eligible', '?')} checked",
        ]
        event_ids = []
        for company in industry.get("companies", [])[:2]:
            lines.append(f"\n{company.get('ticker', '?')} · {company.get('name', '')}")
            for event_id in company.get("event_ids", [])[:1]:
                event = events.get(event_id)
                if event is None:
                    lines.append("Event evidence unavailable in this page.")
                    continue
                previous = prior.get(event.get("event_key"))
                if previous and previous.get("revision") == event.get("revision"):
                    lines.append("Unchanged event revision since the previous delivered report.")
                    if previous.get("materiality") != event.get("materiality"):
                        lines.append(
                            f"Assessment changed: {previous.get('materiality')} → "
                            f"{event.get('materiality')} (missing values are unassessed)."
                        )
                lines.append(event_text(event))
                event_ids.append(event_id)
                shown.add(event_id)
        text = "\n".join(lines)
        from news_agent.bot.handlers import split_telegram_message

        chunks.extend(
            {"text": part, "event_ids": event_ids} for part in split_telegram_message(text)
        )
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
        chunks.append(
            {"text": "Wider market event\n" + event_text(event), "event_ids": [event["event_id"]]}
        )
    if not shown and len(chunks) == 1:
        chunks.append(
            {
                "text": "No reportable events in this view. Check the collection and "
                "coverage status above; silence does not establish a quiet market.",
                "event_ids": [],
            }
        )
    chunks[-1]["text"] += "\n\nInformational research, not investment advice."
    from news_agent.bot.handlers import split_telegram_message

    chunks = [
        {"text": part, "event_ids": chunk["event_ids"]}
        for chunk in chunks
        for part in split_telegram_message(chunk["text"])
    ]
    return {
        "text": "\n\n".join(chunk["text"] for chunk in chunks),
        "chunks": chunks,
        "context": {
            key: envelope.get(key) for key in ("run_id", "as_of", "list_version", "score_version")
        }
        | {
            "renderer_version": RENDERER_VERSION,
            "revisions": {str(key): value["revision"] for key, value in events.items()},
            "tickers": {
                company["ticker"]: company.get("event_ids", [])
                for industry in envelope.get("items", [])
                for company in industry.get("companies", [])
                if company.get("ticker")
            },
            "event_ids": sorted({eid for c in chunks for eid in c["event_ids"]}),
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
    followup = reply is not None and any(
        term in text.lower()
        for term in ("source", "article", "evidence", "why", "changed", "detail")
    )
    if command not in COMMANDS and not followup:
        return False
    allowed = {
        getattr(settings, "daily_research_report_chat_id", 0),
        getattr(settings, "market_alert_chat_id", 0),
    } - {0}
    if (
        update.effective_chat.type != "private"
        or update.effective_chat.id != update.effective_user.id
        or update.effective_chat.id not in allowed
    ):
        await message.reply_text("V2 research is available only in the configured private chat.")
        return True
    factory = data["session_factory"]
    if command in COMMANDS:
        if command == "/themes" and settings.theme_discovery_mode != "publish":
            await message.reply_text("Published themes are not enabled yet.")
            return True
        if command == "/timeline" and (
            not 2 <= len(parts) <= 4 or any(len(ticker) > 16 for ticker in parts[1:])
        ):
            await message.reply_text("Use /timeline MU (up to three tickers).")
            return True
        if command == "/timeline":
            pinned_run = None
            for ticker in parts[1:]:
                envelope = await query_view(
                    settings,
                    factory,
                    "get_company_timeline",
                    {
                        "ticker": ticker.upper().lstrip("$"),
                        "limit": 5,
                        **({"run_id": pinned_run} if pinned_run else {}),
                    },
                )
                pinned_run = envelope.get("run_id") or pinned_run
                text = (
                    coverage_text(envelope)
                    + "\n\n"
                    + "\n\n".join(event_text(event) for event in envelope.get("items", []))
                )
                if envelope.get("status") in {"unavailable", "invalid_request"}:
                    text += "\nCompany coverage cannot be inferred. Try again after publication."
                elif not envelope.get("items"):
                    text += "\nNo retained events for this ticker in the selected view."
                text = ticker.upper().lstrip("$") + "\n" + text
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
            envelope = await query_view(settings, factory, "get_themes", {"limit": 10})
            text = (
                coverage_text(envelope)
                + "\n\n"
                + "\n".join(theme_text(theme) for theme in envelope.get("items", []))
            )
            if (
                envelope.get("status") not in {"unavailable", "invalid_request"}
                and not envelope.get("items")
            ):
                text += "\nNo approved themes are available in this snapshot."
            await _reply_chunks(message, text)
        else:
            envelope = await query_view(settings, factory, "get_market_changes", {"limit": 100})
            await _reply_chunks(message, render_changes(envelope)["text"])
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

    urls = [
        line.rsplit("\n", 1)[-1]
        for line in source_lines(evidence or [])
        if "\nhttps://" in line or "\nhttp://" in line
    ]
    markup = (
        InlineKeyboardMarkup(
            [
                [InlineKeyboardButton(f"Source {index}", url=url)]
                for index, url in enumerate(urls, 1)
            ]
        )
        if urls
        else None
    )
    for chunk in split_telegram_message(text):
        if markup:
            await message.reply_text(chunk, reply_markup=markup)
        else:
            await message.reply_text(chunk)
