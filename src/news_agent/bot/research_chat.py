"""Private requested reads. No scheduler, approval, notification or delivery-baseline writes."""

import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import Bot, BotCommandScopeChat, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from news_agent.agent.router import skills_response
from news_agent.bot.access import private_reader
from news_agent.bot.public_evidence import public_evidence
from news_agent.bot.research_replies import remember_report, resolve_reply
from news_agent.bot.research_status import research_status
from news_agent.discovery.delivery import PrivateInbox
from news_agent.discovery.reports import Report, ReportRequest, _render, run_report
from news_agent.settings import Settings
from news_agent.v2.client import read_discovery

logger = logging.getLogger(__name__)

MENU = {
    "help": "How to test the research bot",
    "status": "Feed health, collection times and discovery budget",
    "discovery": "Private leads and latest deduplication counts",
    "evidence": "Find public press links by company or topic",
    "evidence_today": "Today's public market headlines with links",
    "research": "Daily research or a named company",
    "weekly": "Weekly research review",
    "company": "Company milestones and supporting events",
    "themes": "Approved themes and linked companies",
    "changes": "Latest completed V2 research",
    "timeline": "Completed V2 company timeline",
    "skills": "Research, sources, memory and administration",
}
HELP = """Hello Stock · Private research

/status — Check collection and coverage
/discovery — Inspect private leads and copies
/evidence NVDA — Search seven days of public headlines
/evidence_today — Today's public market headlines, unverified

/research — What changed today?
/weekly — What changed this week?
/company NVDA — Company research
/themes — Approved themes
/theme memory — Investigate one theme

Try “What happened with NVDA?” or /research yesterday.
Use YYYY-MM-DD for a past date. Reply to a result with “evidence 1” for its exact source.

/changes and /timeline NVDA open the earlier V2 views. /skills lists other commands.
New research notifications are off."""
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
FOLLOWUP = re.compile(
    r"\b(?:sources?|articles?|evidence|why|changed|links?|citations?|details?|item)\b|^\d+$", re.I
)


async def install_menu(bot: Bot, settings: Settings) -> None:
    if not settings.telegram_owner_user_id or not settings.telegram_research_token:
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


async def _prepare(data: dict, owner: int, message, now: datetime):
    text = (message.text or "").strip()
    parts = text.split(maxsplit=1)
    command = parts[0].split("@")[0].lower() if parts else ""
    factory, settings = data["session_factory"], data["settings"]
    if command in {"/start", "/help", "/skills"}:
        return HELP + ("\n\n" + skills_response() if command == "/skills" else "")
    if command in {"/status", "/discovery"}:
        return await research_status(factory, settings, discovery=command == "/discovery")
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
        items = await public_evidence(factory, "", now, since=start)
        if not items:
            return "No matching public market headlines found for today."
        req = ReportRequest(skill="public-news", subject="Today", start=start, end=now)
        return req, Report("complete", "", "", [], items=items)
    if command.startswith("/") and command not in {
        "/research",
        "/weekly",
        "/company",
        "/theme",
        "/themes",
        "/evidence",
    }:
        return None
    reply = getattr(message, "reply_to_message", None)
    selected = None
    if reply and (not command.startswith("/") or command == "/evidence") and FOLLOWUP.search(text):
        selected = await resolve_reply(
            factory, owner, reply.message_id, text.removeprefix("/"), now
        )
        if isinstance(selected, str):
            return selected
        if selected is None:
            if not re.search(r"source|article|evidence|why|changed|detail", text, re.I):
                return "No saved evidence for that message. Reply to the original result."
            # Existing alerts and V2 reports have their own exact reference resolver.
            return None if not command.startswith("/") else "Reply to a saved research result."
    if (command == "/evidence" and selected is None) or isinstance(selected, int):
        query = parts[1] if len(parts) == 2 else ""
        if selected is None and not query:
            return "Use /evidence NVDA or /evidence memory to search public headlines."
        items = await public_evidence(factory, query, now, observation_id=selected)
        if not items:
            if selected is not None:
                return "The original article is unavailable or superseded. No replacement was used."
            return "No accessible public headlines matched in the last seven days."
        req = ReportRequest(skill="public-news", start=now - timedelta(days=7), end=now)
        return req, Report("complete", "", "", [], items=items)
    if selected is None:
        graph = data["chat_graph"]
        try:
            selected = await graph.main_agent.select_research(
                text, now, harness=graph.harness, owner=owner
            )
        except ValueError:
            return CLARIFY
        if selected is None:
            return CLARIFY if command.startswith("/") else None
    return selected, await _report(data, selected, owner)


def _pages(req: ReportRequest, report: Report):
    """Keep each page's numbering, warnings and saved references together."""
    label = LABELS[req.skill]
    if req.subject:
        label += " · " + " ".join(req.subject.split())[:80]
    stamp = (req.as_of or req.end).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    heading = f"{label}\nAs of {stamp}"
    if report.ranking_note:
        heading += "\n" + report.ranking_note
    if report.selection_note:
        heading += "\n" + report.selection_note
    elif report.fallback:
        heading += "\nUsing the original ranking (B)."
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
        elif report.status == "unavailable":
            reason = "The requested evidence is unavailable. No other source was substituted."
        elif report.status == "complete":
            reason = "No qualifying items in this period."
            if report.policy == "C":
                reason = "The agent reviewed the shortlist and selected no items."
        yield heading + "\n" + reason, report
        return
    if report.status != "complete":
        heading += "\nIncomplete coverage. Corrections only."
    lines, corrections, items = [], [], []
    hint = "\n\nReply with “evidence 1” for the first item's sources."
    for index, row in enumerate(rows):
        correction = index < len(report.corrections)
        card = _render([] if correction else [row], [row] if correction else [], "complete", False)
        if len(card) > 3500:
            card = "Full evidence exceeds the message limit. Request a narrower result."
        if lines and len(heading + "\n\n".join(lines) + card + hint) > 3800:
            yield (
                heading + "\n\n" + "\n\n".join(lines) + hint,
                replace(report, corrections=corrections, items=items),
            )
            lines, corrections, items = [], [], []
        lines.append(f"{len(lines) + 1}. {card}")
        (corrections if correction else items).append(row)
    yield (
        heading + "\n\n" + "\n\n".join(lines) + hint,
        replace(report, corrections=corrections, items=items),
    )


async def handle_research(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    data = context.application.bot_data
    owner = data["settings"].telegram_owner_user_id
    if not (
        getattr(data["settings"], "telegram_research_token", None)
        and owner
        and update.effective_user.id == owner
        and private_reader(data["settings"], update.effective_chat, update.effective_user)
    ):
        return False
    message = update.message
    try:
        result = await _prepare(data, owner, message, datetime.now(UTC))
    except Exception as exc:
        logger.warning("Private research unavailable (%s)", type(exc).__name__)
        result = "Research is temporarily unavailable. Try /status or /help."
    if result is None:
        return False
    if isinstance(result, str):
        await message.reply_text(result, disable_web_page_preview=True)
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
