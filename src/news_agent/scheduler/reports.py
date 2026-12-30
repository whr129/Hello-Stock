import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import async_sessionmaker
from telegram import Bot
from telegram.error import BadRequest, Forbidden, RetryAfter

from news_agent.bot.access import private_target_allowed
from news_agent.bot.handlers import split_telegram_message
from news_agent.harness.contracts import HarnessRequest
from news_agent.settings import Settings
from news_agent.storage.repositories import RuntimeRunRepository

logger = logging.getLogger(__name__)


class DailyResearchReportService:
    def __init__(self, session_factory: async_sessionmaker, settings: Settings) -> None:
        self.session_factory = session_factory
        self.settings = settings

    async def deliver_if_due(self, now: datetime) -> None:
        if not self.settings.daily_research_report_enabled or not self.settings.telegram_bot_token:
            return
        chat_id = self.settings.daily_research_report_chat_id
        if not private_target_allowed(self.settings, chat_id):
            return
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        local_now = now.astimezone(ZoneInfo(self.settings.daily_research_report_timezone))
        if local_now.strftime("%H:%M") < self.settings.daily_research_report_time:
            return

        # Keep the lock in a separate transaction while delivery progress is committed.
        try:
            async with self.session_factory() as lock_session:
                if await RuntimeRunRepository(lock_session).lock_daily_research_report():
                    await self._deliver(local_now.date().isoformat(), now, chat_id)
        except Exception:
            # A report failure must not stop ingestion or memory processing.
            logger.exception("daily research report failed")

    async def _deliver(self, report_date: str, now: datetime, chat_id: int) -> None:
        async with self.session_factory() as session:
            repository = RuntimeRunRepository(session)
            run = await repository.get_daily_research_report(report_date)
            if run is not None:
                metadata = dict(run.run_metadata)
                v2 = metadata.get("v2", bool(metadata.get("v2_context")))
                if (
                    metadata.get("target_chat_id") != chat_id
                    or v2 != self.settings.v2_reports_enabled
                    or metadata.get("delivery_status") == "unknown"
                ):
                    return
                if run.status == "completed":
                    return
                if metadata.get("attempts", 0) >= self.settings.daily_research_report_max_attempts:
                    return
                last_attempt = datetime.fromisoformat(metadata["last_attempt_at"])
                if (now - last_attempt).total_seconds() < (
                    self.settings.daily_research_report_retry_seconds
                ):
                    return
            else:
                metadata = {
                    "report_date": report_date,
                    "timezone": self.settings.daily_research_report_timezone,
                    "target_chat_id": chat_id,
                    "v2": self.settings.v2_reports_enabled,
                    "attempts": 0,
                    "chunks_sent": 0,
                }
                run = await repository.start(
                    workflow="daily_research_report",
                    trigger=report_date,
                    chat_id=chat_id,
                    metadata=metadata,
                )

            run_id = run.id
            metadata.update(
                attempts=metadata["attempts"] + 1,
                last_attempt_at=now.isoformat(),
                delivery_status="sending",
            )
            await repository.update_metadata(run_id, metadata)
            await session.commit()
            try:
                if not metadata.get("text"):
                    if getattr(self.settings, "v2_reports_enabled", False):
                        rendered = await self._build_v2_report(metadata, now)
                        metadata["text"] = rendered["text"]
                        metadata["v2_chunks"] = rendered["chunks"]
                        metadata["v2_context"] = rendered["context"]
                    else:
                        metadata["text"] = await self._build_report(report_date, now)
                    await repository.update_metadata(run_id, metadata)
                    await session.commit()
                chunks = (
                    [chunk["text"] for chunk in metadata["v2_chunks"]]
                    if metadata.get("v2_chunks")
                    else split_telegram_message(metadata["text"])
                )
                async with Bot(token=self.settings.telegram_bot_token) as bot:
                    for index in range(metadata["chunks_sent"], len(chunks)):
                        # Persist uncertainty before I/O, including legacy sends. Only an
                        # explicit rejection permits retry of this chunk.
                        metadata["delivery_status"] = "unknown"
                        await repository.update_metadata(run_id, metadata)
                        await session.commit()
                        try:
                            receipt = await bot.send_message(chat_id=chat_id, text=chunks[index])
                        except (BadRequest, Forbidden, RetryAfter):
                            metadata["delivery_status"] = "failed"
                            raise
                        message_id = getattr(receipt, "message_id", None)
                        if type(message_id) is not int or message_id <= 0:
                            raise RuntimeError("Telegram did not confirm the message ID")
                        ids = list(metadata.get("message_ids", []))
                        ids.extend([None] * (index - len(ids)))
                        ids.append(message_id)
                        metadata.update(
                            chunks_sent=index + 1, message_ids=ids, delivery_status="sending"
                        )
                        await repository.update_metadata(run_id, metadata)
                        await session.commit()
            except Exception as exc:
                await session.rollback()
                if metadata.get("delivery_status") == "unknown":
                    logger.error("Daily report has an unconfirmed send, reconcile run %s", run_id)
                    return
                metadata.update(delivery_status="failed", delivery_error=str(exc))
                await repository.update_metadata(run_id, metadata)
                await repository.finish(run_id, status="failed", summary="Daily report failed")
                await session.commit()
                logger.warning("daily research report delivery failed: %s", exc)
                return

            metadata.update(delivery_status="delivered", delivered_at=datetime.now(UTC).isoformat())
            metadata["delivery_error"] = None
            await repository.update_metadata(run_id, metadata)
            await repository.finish(
                run_id, status="completed", summary=f"Daily research report for {report_date}"
            )
            await session.commit()

    async def _build_report(self, report_date: str, now: datetime) -> str:
        from news_agent.harness.service import StockNewsHarness

        harness = StockNewsHarness(self.session_factory, self.settings)
        context = harness.context(
            principal="daily-research-report",
            profile="scheduled",
            data={"report_date": report_date},
        ).model_copy(update={"as_of": now})
        result = await harness.run(
            HarnessRequest(operation="research.report", profile="scheduled"),
            context,
        )
        if not result.ok:
            raise RuntimeError(f"Daily research report unavailable: {result.status}")
        return result.data["response"]

    async def _build_v2_report(self, metadata: dict, now: datetime) -> dict:
        from sqlalchemy import select

        from news_agent.storage.models import RuntimeRun
        from news_agent.v2.reads import read_query
        from news_agent.v2.telegram import DAILY_RENDERER_VERSION, render_changes

        async with self.session_factory() as session:
            envelope = await read_query(session, "get_market_changes", {"limit": 100}, now=now)
            if not envelope.get("run_id"):
                raise RuntimeError("No completed v2 research run is available")
            cutoff = datetime.fromisoformat(envelope["as_of"])
            local_day = cutoff.astimezone(ZoneInfo(metadata["timezone"])).date()
            if cutoff > now or local_day.isoformat() != metadata["report_date"]:
                raise RuntimeError("No completed v2 research run for this report date")
            previous = await session.scalar(
                select(RuntimeRun)
                .where(
                    RuntimeRun.workflow == "daily_research_report",
                    RuntimeRun.status == "completed",
                    RuntimeRun.chat_id == metadata["target_chat_id"],
                    RuntimeRun.run_metadata["timezone"].as_string() == metadata["timezone"],
                    RuntimeRun.run_metadata["v2_context"]["renderer_version"].as_string()
                    == DAILY_RENDERER_VERSION,
                )
                .order_by(RuntimeRun.started_at.desc())
                .limit(1)
            )
            baseline = None
            if previous:
                pinned = (previous.run_metadata or {}).get("v2_context", {}).get("run_id")
                if pinned:
                    baseline = await read_query(
                        session, "get_market_changes", {"run_id": pinned, "limit": 100}, now=now
                    )
                    displayed = previous.run_metadata["v2_context"].get("event_ids")
                    if baseline.get("run_id") == pinned and displayed is not None:
                        baseline["events"] = [
                            event for event in baseline["events"] if event["event_id"] in displayed
                        ]
                    else:
                        baseline = None
            return render_changes(envelope, baseline=baseline, summary_only=True)
