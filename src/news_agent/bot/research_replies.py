"""Confirmed owner replies reuse exact report references and the original read cutoff."""

import re
from datetime import UTC, datetime
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from news_agent.discovery.reports import Report, ReportRequest
from news_agent.storage.models import RuntimeRun

WORKFLOW = "discovery_chat_report"
ITEM_NUMBER = re.compile(
    r"(?:show me (?:the )?)?(?:(?:evidence|sources?|details?|item|links?|articles?)\s+)?#?(\d+)",
    re.I,
)
GENERAL_REPLY = re.compile(
    r"(?:(?:can|could) you |please )?(?:(?:show|give|send) (?:me )?|what (?:are|is) )?"
    r"(?:the )?(?:evidence|sources?|articles?|links?|citations?|details?|why|what changed|"
    r"tell me more|more details)(?: (?:for (?:this|that|it)|please))?",
    re.I,
)


class PoolReference(NamedTuple):
    observation_id: int


def _receipt(owner: int, message_id: int):
    return select(RuntimeRun).where(
        RuntimeRun.workflow == WORKFLOW,
        RuntimeRun.telegram_user_id == owner,
        RuntimeRun.chat_id == owner,
        RuntimeRun.status == "completed",
        RuntimeRun.run_metadata["message_id"].as_integer() == message_id,
    )


async def remember_report(
    factory: async_sessionmaker[AsyncSession],
    owner: int,
    message_id: int,
    request: ReportRequest,
    report: Report,
) -> None:
    """Call after Telegram confirms delivery. Retention follows existing runtime policy."""
    if owner <= 0 or message_id <= 0 or request.trigger != "requested":
        raise ValueError("A confirmed requested report in the owner's private chat is required")
    items = []
    for row in [*report.corrections, *report.items]:
        refs = row.get("refs")
        if (
            not isinstance(row.get("id"), str)
            or not row["id"]
            or not isinstance(refs, list)
            or not 1 <= len(refs) <= 20
            or any(not isinstance(ref, str) or not ref or len(ref) > 512 for ref in refs)
        ):
            raise ValueError("Invalid report references")
        item = {"id": row["id"], "refs": list(dict.fromkeys(refs))}
        if row.get("pool") is True:
            item["pool"] = True
        items.append(item)
    metadata = {
        "version": 1,
        "public_news": request.skill == "public-news",
        "message_id": message_id,
        "start": request.start.isoformat(),
        "end": request.end.isoformat(),
        "as_of": (request.as_of or request.end).isoformat(),
        "items": items,
    }
    async with factory.begin() as session:
        await session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(f"{WORKFLOW}:{owner}:{message_id}")))
        )
        prior = await session.scalar(_receipt(owner, message_id))
        if prior:
            if prior.run_metadata != metadata:
                raise ValueError("A confirmed message cannot change its evidence")
            return
        session.add(
            RuntimeRun(
                workflow=WORKFLOW,
                trigger="telegram",
                telegram_user_id=owner,
                chat_id=owner,
                status="completed",
                completed_at=datetime.now(UTC),
                run_metadata=metadata,
            )
        )


async def resolve_reply(
    factory: async_sessionmaker[AsyncSession],
    owner: int,
    message_id: int,
    text: str,
    now: datetime,
) -> ReportRequest | PoolReference | int | str | None:
    """Return a pinned exact lookup. MCP rechecks current rights and withdrawal warnings."""
    if owner <= 0 or message_id <= 0:
        return None
    async with factory() as session:
        saved = await session.scalar(_receipt(owner, message_id))
    if saved is None:
        return None
    try:
        meta = saved.run_metadata
        if meta["version"] != 1 or now.utcoffset() is None:
            raise ValueError("Invalid receipt")
        request = ReportRequest(
            skill="research-followup", start=meta["start"], end=meta["end"], as_of=meta["as_of"]
        )
        if request.as_of > now:
            raise ValueError("Future receipt")
        items = meta["items"]
        if not isinstance(items, list):
            raise ValueError("Invalid receipt")
        if not items:
            return (
                "That report has no saved evidence items. Request a new report to check coverage."
            )
        prompt = text.strip().rstrip("?.!").strip()
        selection = ITEM_NUMBER.fullmatch(prompt)
        if selection:
            index = int(selection[1]) - 1
            if not 0 <= index < len(items):
                return f"Choose an item from 1 to {len(items)} by replying with 'evidence 1'."
        elif len(items) == 1 and GENERAL_REPLY.fullmatch(prompt):
            index = 0
        else:
            return (
                f"That report has {len(items)} items. Reply to the report with 'evidence 1', "
                "or the number of the item you want. Corrections appear first."
            )
        refs = items[index]["refs"]
        if (
            not isinstance(refs, list)
            or not 1 <= len(refs) <= 20
            or any(not isinstance(ref, str) or not ref or len(ref) > 512 for ref in refs)
        ):
            raise ValueError("Invalid receipt references")
        if meta.get("public_news") is True:
            key = items[index]["id"]
            if not re.fullmatch(r"[1-9]\d{0,9}", key) or refs != ["news:" + key]:
                raise ValueError("Invalid news reference")
            if items[index].get("pool") is True:
                return PoolReference(int(key))
            return int(key)
        return ReportRequest(**{**request.model_dump(), "references": tuple(refs)})
    except (KeyError, TypeError, ValueError, OverflowError):
        return "The saved evidence reference is unavailable. Request a new report."
