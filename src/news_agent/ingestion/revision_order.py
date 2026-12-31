"""Preserve the current public RSS revision when an older response is replayed."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from news_agent.ingestion.dedupe import exact_content_key
from news_agent.storage.models import Source
from news_agent.v2.models import MarketObservation

_CONTEXT = (
    "issuer_id",
    "issuer_ticker",
    "tickers",
    "fiscal_period",
    "accession_number",
    "filing_form",
    "filing_items",
    "release_id",
    "event_type",
    "withdrawn",
    "scope_id",
)


def _clock(published: datetime | None, metadata: dict, now: datetime) -> datetime | None:
    try:
        updated = datetime.fromisoformat(metadata.get("updated_parsed", ""))
    except (TypeError, ValueError):
        updated = None
    dates = [d for d in (published, updated) if d and d.utcoffset() is not None and d <= now]
    return max(dates, default=None)


async def stale_rss_revision(
    session: AsyncSession,
    source: Source | None,
    *,
    url: str,
    title: str,
    body: str,
    published_at: datetime | None,
    metadata: dict,
    now: datetime,
    prior: MarketObservation | None = None,
    stored_publication: datetime | None = None,
    stored_metadata: dict | None = None,
) -> bool:
    if source is None or source.owner_user_id is not None:
        return False
    # Dedicated collectors write the observation first. Their article is a projection of it.
    if source.provider != "rss" and (
        prior is None or source.provider not in {"issuer_rss", "gdelt_gal"}
    ):
        return False
    if metadata.get("publication_time_recovered") is True:
        return False
    identity = f"source:{source.id}"
    key = str(metadata.get("provider_key") or url)[:2048]
    if prior is None:
        prior = await session.scalar(
            select(MarketObservation)
            .where(
                MarketObservation.source_identity == identity,
                MarketObservation.provider_key == key,
            )
            .order_by(MarketObservation.revision.desc())
            .limit(1)
        )
    incoming = _clock(published_at, metadata, now)
    previous = _clock(stored_publication, stored_metadata or {}, now)
    if prior is not None:
        if (
            prior.title == title
            and prior.excerpt == (body[:8000] or None)
            and (
                len(body) < 8000
                or prior.metadata_json.get("copy_key") == exact_content_key(title, body)
            )
            and all(prior.metadata_json.get(k) == metadata.get(k) for k in _CONTEXT)
        ):
            return False
        observed_clock = _clock(prior.published_at, prior.metadata_json, now)
        previous = max((d for d in (previous, observed_clock) if d is not None), default=None)
    if incoming is not None and previous is not None:
        # Feedparser emits second precision, even when the stored timestamp includes fractions.
        if incoming < previous and incoming != previous.replace(microsecond=0):
            return True
        if incoming > previous:
            return False
    if prior is None or prior.revision == 1:
        return False
    # shortcut: inspect 32 matching historical bodies; widen if publishers exceed this churn.
    history = await session.scalars(
        select(MarketObservation)
        .where(
            MarketObservation.source_identity == identity,
            MarketObservation.provider_key == key,
            MarketObservation.revision < prior.revision,
            MarketObservation.title == title,
            MarketObservation.excerpt == (body[:8000] or None),
            MarketObservation.published_at == published_at,
        )
        .order_by(MarketObservation.revision.desc())
        .limit(32)
    )
    for row in history:
        if len(body) >= 8000 and (
            row.metadata_json.get("copy_key") != exact_content_key(title, body)
        ):
            continue
        if all(row.metadata_json.get(k) == metadata.get(k) for k in _CONTEXT):
            return True
    return False
