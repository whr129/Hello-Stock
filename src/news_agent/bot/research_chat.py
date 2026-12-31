"""Private requested reads. No scheduler, approval, notification or delivery-baseline writes."""

import asyncio
import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import Bot, BotCommandScopeChat, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from news_agent.agent.router import NON_TICKER_WORDS, skills_response
from news_agent.bot.access import private_reader
from news_agent.bot.company_registry import registry_response
from news_agent.bot.handlers import split_telegram_message
from news_agent.bot.pool_evidence import pool_evidence
from news_agent.bot.public_evidence import public_evidence
from news_agent.bot.research_replies import (
    GENERAL_REPLY,
    ITEM_NUMBER,
    PoolReference,
    remember_report,
    resolve_reply,
)
from news_agent.bot.research_status import research_status
from news_agent.digest import daily_digest
from news_agent.discovery.delivery import PrivateInbox
from news_agent.discovery.reports import Report, ReportDateError, ReportRequest, _render, run_report
from news_agent.ingestion.dedupe import normalize_title
from news_agent.research.extraction import _alias_map_from_settings
from news_agent.research.reporting import format_source_health
from news_agent.settings import Settings
from news_agent.storage.repositories import SourceRepository
from news_agent.v2.client import read_discovery
from news_agent.v2.feed_catalog import ISSUER_FEEDS

logger = logging.getLogger(__name__)
EXPLICIT_SYMBOL = re.compile(r"\$[a-zA-Z]{1,5}(?:[.-][a-zA-Z])?|[A-Z]{1,5}(?:[.-][A-Z])?")

MENU = {
    "digest": "Read the last 24 hours with links and a possible research lead",
    "evidence": "Search seven days of public headlines by company or topic",
    "registry": "Look up a company, alias or official feed",
    "sourcehealth": "Check which sources refreshed",
    "help": "How to check a story and reopen its source",
    "skills": "Sources, runtime, memory and other commands",
}
HELP = """Hello Stock · Private research

/digest — Last 24 hours of collected news and related stories
/evidence battery storage — Find links from the past seven days
/registry NVDA — Check a company or its feed
/sourcehealth — Check collection gaps

Reply to a result with “evidence 1” to reopen the first source.
Headlines are unverified. A shared phrase is a research lead, not a prediction.
/skills lists source, memory and runtime commands."""
LABELS = {
    "daily-research": "Daily research",
    "weekly-review": "Weekly review",
    "company-research": "Company research",
    "theme-research": "Theme research",
    "research-followup": "Research follow-up",
    "public-news": "Public press · unverified headlines",
}
CLARIFY = (
    "Choose one company, theme or period. Try /company NVDA, /theme memory or /research YYYY-MM-DD."
)


async def install_menu(bot: Bot, settings: Settings) -> None:
    if not settings.telegram_owner_user_id:
        return
    try:
        await bot.set_my_commands(
            list(MENU.items()), scope=BotCommandScopeChat(settings.telegram_owner_user_id)
        )
    except TelegramError as exc:
        logger.warning("Private command menu unavailable (%s)", type(exc).__name__)


async def _report(data: dict, req: ReportRequest, owner: int) -> Report:
    settings = data["settings"]
    if req.skill == "research-followup" and not req.references:
        async with data["session_factory"]() as session:
            baseline = await session.run_sync(
                lambda sync: PrivateInbox(owner).baseline(
                    sync.connection(), "daily", zone=settings.daily_research_report_timezone
                )
            )
        if not baseline or not req.end - timedelta(days=366) <= baseline < req.end:
            return Report(
                "clarify", "No compatible confirmed daily delivery to compare yet.", "", []
            )
        req = req.model_copy(update={"baseline": baseline})

    async def read(tool: str, args: dict) -> dict:
        return await read_discovery(settings, tool, args)

    selector = None
    if settings.discovery_ranking_launch_json and req.skill in {"daily-research", "weekly-review"}:
        selector = data["chat_graph"].main_agent.report_selector(req, data["session_factory"])
    result = await run_report(req, read, select_c=selector)
    if selector:
        logger.info(
            "Research selection skill=%s status=%s policy=%s fallback=%s",
            req.skill,
            result.status,
            result.policy,
            result.fallback,
        )
    return result


def _research_text(text: str, settings: Settings) -> str:
    """Pin short company turns before considering an older reply or a model."""
    phrase = " ".join(text.rstrip("?.!").split())
    if (
        text.startswith("/")
        or len(phrase) > 256
        or phrase.casefold()
        in {
            "hi",
            "hello",
            "hey",
            "ok",
            "okay",
            "yes",
            "no",
            "thanks",
            "help",
            "ai",
        }
    ):
        return text
    if re.fullmatch(
        r"(?:(?:show|give) me )?(?:the )?(?:today['’]s |daily )?rank(?:ing)?s?(?: today)?",
        phrase,
        re.I,
    ):
        return "/research"
    themes = re.fullmatch(
        r"(?:what are|show me|list) (?:the )?(?:(?:strongest|top|approved|leading) )?"
        r"themes (this week|today)",
        phrase,
        re.I,
    )
    if themes:
        return "/weekly" if themes[1].casefold() == "this week" else "/themes"
    aliases = _alias_map_from_settings(settings)
    symbols = set(aliases.values()) | ISSUER_FEEDS.keys()
    names = re.split(r"\s*(?:,|/|&|\band\b|\bor\b)\s*", phrase, flags=re.I)
    if len(names) > 1 and all(
        aliases.get(name.casefold(), name.lstrip("$").upper()) in symbols
        or EXPLICIT_SYMBOL.fullmatch(name)
        for name in names
    ):
        raise ValueError("Choose one company")
    match = re.fullmatch(
        r"(?:(?:what about|how about|what changed (?:with|for)|what happened (?:with|to)|"
        r"(?:can you )?(?:pull|show me) (?:the )?(?:stored |company )?research for|"
        r"rank|research(?: company)?) )?(\$?[\w. -]+?)(?: (today|yesterday|\d{4}-\d\d-\d\d))?",
        phrase,
        re.I,
    )
    if not match:
        return text
    name, day = match.groups()
    ticker = aliases.get(name.casefold(), name.lstrip("$").upper())
    if ticker in symbols or (EXPLICIT_SYMBOL.fullmatch(name) and ticker not in NON_TICKER_WORDS):
        return f"/company {ticker}" + (f" {day}" if day else "")
    if (
        re.fullmatch(r"(?:what|how) about (?:it|this|that|them)", phrase, re.I)
        or re.fullmatch(r"\$[a-zA-Z]{1,5}|[A-Z]{2,5}", name)
        or len(symbols.intersection(name.upper().split())) > 1
    ):
        raise ValueError("Ambiguous company")
    return text


async def _press(
    factory,
    now,
    *,
    query="",
    since=None,
    observation_id=None,
    gap=False,
    pool_limit=0,
    pool_only=False,
    pool_ranking="B",
):
    if query and (len(query) > 128 or not re.fullmatch(r"\$?[\w .+-]+", query)):
        return CLARIFY
    items = (
        []
        if pool_only
        else await public_evidence(factory, query, now, since=since, observation_id=observation_id)
    )
    if pool_only or pool_limit:
        try:
            async with asyncio.timeout(2):
                leads = await pool_evidence(
                    factory,
                    now,
                    query=query,
                    since=since,
                    observation_id=observation_id,
                    ranking=pool_ranking,
                )
            titles = {normalize_title(row["title"]) for row in items}
            urls = {row.get("source", "").split("\n")[-1] for row in items}
            items = list(items)
            max_items = len(items) + (pool_limit or 10)
            for row in leads:
                title = normalize_title(row["title"])
                url = row.get("source", "").split("\n")[-1]
                if title in titles or (url and url in urls):
                    continue
                items.append(row)
                if len(items) == max_items:
                    break
                titles.add(title)
                urls.add(url)
        except Exception as exc:
            logger.warning("Discovery pool read unavailable (%s)", type(exc).__name__)
            if pool_only:
                return "Discovery pool links are temporarily unavailable. Try /status."
    if observation_id is not None and not items:
        return "The original article is unavailable or superseded. No replacement was used."
    window = "Last seven days"
    if since is not None and now - since <= timedelta(hours=25):
        window = "Today"
    if pool_only:
        window = "Observed last seven days"
    label = f"{query} · {window}" if query else window
    reason = "No verified issuer roster at this cutoff. No ranking was produced." if gap else ""
    if not items:
        missing = "discovery pool links" if pool_only else "public headlines"
        return f"{reason}\n{label} · No matching {missing} available.".strip()
    req = ReportRequest(
        skill="public-news",
        subject=None if observation_id else label[:128],
        start=since or now - timedelta(days=7),
        end=now,
    )
    return req, Report("complete", "", "", [], items=items, selection_note=reason)


async def _prepare(data: dict, owner: int, message, now: datetime):
    text = (message.text or "").strip()
    settings = data["settings"]
    parts = text.split(maxsplit=1)
    command = parts[0].split("@")[0].lower() if parts else ""
    if command in {"/start", "/help", "/skills"}:
        return HELP + (
            "\n\n" + skills_response(private_research=True) if command == "/skills" else ""
        )
    if command == "/digest":
        if len(parts) > 1:
            return "Use /digest on its own, or /evidence followed by a topic."
        return await daily_digest(data["session_factory"], now)
    # Legacy reports are a separate opt-in. Plain owner chat must not need a discovery token.
    discovery = bool(getattr(settings, "telegram_research_token", None))
    if not discovery:
        archived = getattr(settings, "v2_telegram_enabled", False) and getattr(
            settings, "v2_reports_enabled", False
        )
        if not archived and text.lower() in {"/research", "what changed today?"}:
            return await daily_digest(data["session_factory"], now)
        if command in {"/leads", "/discovery", "/weekly", "/theme"} or (
            command == "/themes" and not getattr(settings, "v2_telegram_enabled", False)
        ):
            return "Try /digest for related stories or /evidence followed by a topic."
        if command == "/company":
            text = "/evidence" + (" " + parts[1] if len(parts) > 1 else "")
        elif command not in {"/evidence", "/evidence_today", "/registry", "/sourcehealth"}:
            prompt = " ".join(text.rstrip("?.!").split())
            if not getattr(message, "reply_to_message", None) or not (
                ITEM_NUMBER.fullmatch(prompt) or GENERAL_REPLY.fullmatch(prompt)
            ):
                return None
    factory = data["session_factory"]
    trading = re.fullmatch(
        r"(?:should|can) I (?:buy|sell|trade) (.+?)(?: today| now)?[?.!]*",
        text,
        re.I,
    )
    if trading:
        try:
            target = _research_text(trading[1], settings)
        except ValueError:
            target = ""
        if target.startswith("/company "):
            return (
                f"I can't recommend buying or selling {target.removeprefix('/company ')}. "
                f"Use {target} to review its dated evidence, developments and uncertainties."
            )
    try:
        text = _research_text(text, settings)
    except ValueError:
        return CLARIFY
    parts = text.split(maxsplit=1)
    command = parts[0].split("@")[0].lower() if parts else ""
    if command in {"/status", "/discovery", "/researchstatus"}:
        status = await research_status(factory, settings, discovery=command == "/discovery")
        if command == "/discovery":
            status += "\n/leads [ticker] — Unverified discovery links observed in seven days."
        return status
    if command == "/registry":
        return await registry_response(factory, parts[1] if len(parts) > 1 else "")
    if command == "/leads":
        query = parts[1].strip().lstrip("$").upper() if len(parts) > 1 else ""
        if query and not re.fullmatch(r"[A-Z]{1,5}(?:[.-][A-Z])?", query):
            return "Use /leads or /leads NVDA for discovery links observed in seven days."
        return await _press(
            factory, now, query=query, pool_only=True, pool_ranking=settings.discovery_pool_ranking
        )
    if command == "/sourcehealth":
        async with factory() as session:
            return format_source_health(await SourceRepository(session).list_all())
    if (
        command == "/evidence_today"
        or text.casefold().rstrip("?") == "show today's market headlines"
    ):
        if command == "/evidence_today" and len(parts) > 1:
            return "Use /evidence_today on its own or /evidence NVDA for a company."
        local = now.astimezone(ZoneInfo(settings.daily_research_report_timezone))
        start = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
        if start == now:
            return "The new research day has just started. Try again after the next poll."
        return await _press(factory, now, since=start)
    if command == "/candidates":
        if len(parts) > 1:
            return CLARIFY
        text = "/research"
    elif command == "/signals":
        text = "/company " + (parts[1] if len(parts) > 1 else "")
    elif command.startswith("/") and command not in {
        "/research",
        "/weekly",
        "/company",
        "/theme",
        "/themes",
        "/evidence",
    }:
        return None

    reply = getattr(message, "reply_to_message", None)
    named_sources = re.fullmatch(
        r"(?:(?:what about|show me|give me) (?:the )?)?"
        r"(?:sources?|evidence|articles?|links?) (?:for|about) (\$?[\w. -]{1,128})[?.!]*",
        text,
        re.I,
    )
    if reply and named_sources:
        query = named_sources[1].rstrip("?.!").strip().lstrip("$")
        query = _alias_map_from_settings(settings).get(query.casefold(), query)
        return (
            f"Choose an item from the quoted result, or start a new search for {query}. "
            f"Reply with “evidence 1” for the quoted item, or send /evidence {query}."
        )
    prompt = " ".join(text.removeprefix("/").rstrip("?.!").split())
    if command == "/evidence":
        prompt = "evidence" + (" " + parts[1] if len(parts) > 1 else "")
    if command == "/evidence" and len(parts) > 1 and not parts[1].isdigit():
        return await _press(factory, now, query=parts[1])
    if command == "/evidence" and not reply and len(parts) == 1:
        return "Use /evidence NVDA or /evidence memory to search public headlines."
    selected = None
    followup = ITEM_NUMBER.fullmatch(prompt) or GENERAL_REPLY.fullmatch(prompt)
    if command == "/evidence" or (
        not command.startswith("/") and followup and (reply or prompt.casefold() != "what changed")
    ):
        if not reply:
            return "Reply to the original result with “evidence 1”, or use /evidence NVDA."
        selected = await resolve_reply(factory, owner, reply.message_id, prompt, now)
        if isinstance(selected, str):
            return selected
        if selected is None:
            # Old alerts and V2 reports have their own saved reference resolver.
            if (
                settings.v2_telegram_enabled
                and not command.startswith("/")
                and re.search(r"source|article|evidence|why|changed|detail", text, re.I)
            ):
                return None
            return "No saved evidence for that message. Reply to the original result."
        if isinstance(selected, PoolReference):
            return await _press(
                factory, now, observation_id=selected.observation_id, pool_only=True
            )
        if isinstance(selected, int):
            return await _press(factory, now, observation_id=selected)
    if not discovery:
        return "This saved report needs the original research service. Try /digest."
    if selected is None:
        graph = data["chat_graph"]
        try:
            selected = await graph.main_agent.select_research(
                text, now, harness=graph.harness, owner=owner
            )
        except ReportDateError as exc:
            return str(exc)
        except ValueError:
            return CLARIFY
        if selected is None:
            if command.startswith("/") or re.search(
                r"\b(?:rankings?|rank|evidence)\b|^(?:what|how) about\b", text, re.I
            ):
                return CLARIFY
            return None
    if selected.skill == "company-research" and selected.subject:
        name = selected.subject.lstrip("$")
        ticker = _alias_map_from_settings(settings).get(name.casefold(), name)
        if re.fullmatch(r"[a-zA-Z]{1,5}", ticker):
            selected = selected.model_copy(update={"subject": ticker.upper()})
    report = await _report(data, selected, owner)
    if (
        report.status == "partial"
        and report.no_roster
        and len(report.calls) == 1
        and not report.corrections
        and not report.items
        and selected.as_of is None
        and selected.skill in {"daily-research", "weekly-review", "company-research"}
    ):
        if selected.subject:
            since = None
            if re.search(r"\s(?:today|\d{4}-\d{2}-\d{2})\??$", text, re.I):
                local = now.astimezone(ZoneInfo(settings.daily_research_report_timezone))
                since = local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
            return await _press(
                factory,
                now,
                query=selected.subject,
                since=since,
                gap=True,
                pool_limit=2,
                pool_ranking=settings.discovery_pool_ranking,
            )
        return await _press(
            factory,
            now,
            since=selected.start.astimezone(UTC),
            gap=True,
            pool_limit=5 if selected.skill == "weekly-review" else 2,
            pool_ranking=settings.discovery_pool_ranking,
        )
    return selected, report


def _pages(req: ReportRequest, report: Report, *, reply_hint: bool = True):
    """Keep each page's numbering, warnings and saved references together."""
    label = LABELS[req.skill]
    pool_only = report.items and all(row.get("pool") for row in report.items)
    pool_title = "Discovery pool · unverified leads"
    pool_note = (
        "Observed time, not publication time. No independent confirmation.\n"
        "Data via the GDELT Project · https://www.gdeltproject.org/"
    )
    if pool_only:
        label = pool_title
    if req.subject == "Daily digest" and req.skill == "public-news":
        label = "Daily digest · unverified headlines"
    elif req.subject:
        label += " · " + " ".join(req.subject.split())[:80]
    stamp = (req.as_of or req.end).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    heading = f"{label}\nAs of {stamp}"
    if pool_only:
        heading += "\n" + pool_note
    if report.ranking_note:
        heading += "\n" + report.ranking_note
    if report.selection_note:
        heading += "\n" + report.selection_note
    elif report.fallback:
        heading += "\nUsing the original ranking (B)."
    press = [item for item in report.items if not item.get("pool")]
    if req.skill == "public-news" and len(press) > 1:
        publishers = {item.get("publisher") for item in press}
        if len(publishers) == 1 and None not in publishers:
            heading += "\nOne publisher. No independent confirmation here."
        else:
            heading += "\nHeadlines may share a source. Independent confirmation is unverified."
    rows = report.corrections + report.items
    if not rows:
        reason = report.text
        if report.status == "partial":
            reason = "Verified issuer coverage is incomplete. No ranking was produced."
            if report.no_roster:
                reason = "No verified issuer roster at this cutoff. No ranking was produced."
            if req.skill == "daily-research" and req.as_of is None:
                reason += "\nTap /evidence_today for today’s unverified market headlines and links."
            else:
                reason += "\nTry /discovery for leads or /evidence NVDA for public articles."
        elif report.status == "complete":
            reason = (
                report.text if req.skill == "public-news" else "No qualifying items in this period."
            )
            if report.policy == "C":
                reason = "The agent reviewed the shortlist and selected no items."
        yield heading + "\n" + reason, report
        return
    if report.status != "complete":
        heading += "\nIncomplete coverage. Corrections only."
    lines, corrections, items = [], [], []
    hint = "\n\nReply with “evidence 1” for the first item's sources."
    if not reply_hint:
        hint = ""
    for index, row in enumerate(rows):
        correction = index < len(report.corrections)
        card = _render([] if correction else [row], [row] if correction else [], "complete", False)
        if len(card) > 3500:
            card = "Full evidence exceeds the message limit. Request a narrower result."
        section = ""
        if row.get("pool") and not pool_only:
            section = f"{pool_title}\n{pool_note}\n"
        if lines and len(heading + "\n\n".join(lines) + section + card + hint) > 3800:
            yield (
                heading + "\n\n" + "\n\n".join(lines) + hint,
                replace(report, corrections=corrections, items=items),
            )
            lines, corrections, items = [], [], []
        if items and items[-1].get("pool"):
            section = ""
        lines.append(f"{section}{len(lines) + 1}. {card}")
        (corrections if correction else items).append(row)
    yield (
        heading + "\n\n" + "\n\n".join(lines) + hint,
        replace(report, corrections=corrections, items=items),
    )


async def handle_research(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    data = context.application.bot_data
    owner = data["settings"].telegram_owner_user_id
    if not (
        owner
        and update.effective_user.id == owner
        and private_reader(data["settings"], update.effective_chat, update.effective_user)
    ):
        return False
    message = update.message
    try:
        result = await _prepare(data, owner, message, datetime.now(UTC))
    except Exception as exc:
        logger.warning("Private research unavailable (%s)", type(exc).__name__)
        result = "Research is temporarily unavailable. Try /sourcehealth or /help."
    if result is None:
        return False
    if isinstance(result, str):
        for chunk in split_telegram_message(result):
            await message.reply_text(chunk, disable_web_page_preview=True)
        return True
    req, report = result
    for text, page in _pages(req, report):
        sent = await message.reply_text(text, disable_web_page_preview=True)
        try:
            await remember_report(data["session_factory"], owner, sent.message_id, req, page)
        except Exception as exc:
            # Telegram has accepted this message. Never resend on a storage failure.
            logger.warning("Research receipt unavailable (%s)", type(exc).__name__)
    return True
