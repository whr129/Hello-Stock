import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Protocol, SupportsFloat, SupportsIndex
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from news_agent.ingestion.cleaning import (
    canonical_article_url,
    clean_article_text,
    feed_update_time,
    select_article_revision,
)
from news_agent.ingestion.errors import ConflictingFeedEntries
from news_agent.ingestion.feeds import FeedArticle, is_census_feed, parse_feed, valid_indicator
from news_agent.settings import Settings
from news_agent.storage.models import Source


@dataclass(frozen=True)
class NormalizedIngestItem:
    external_id: str
    url: str
    title: str
    body_text: str | None
    published_at: datetime | None
    author: str | None
    raw_payload: dict
    provider: str
    account: str
    metadata: dict


class FeedItems(list[NormalizedIngestItem]):
    """Poll counters stay out of immutable article metadata."""

    def __init__(self) -> None:
        super().__init__()
        self.cleaning_conflicts = 0
        self.cleaning_rejected = 0
        self.cleaning_duplicates = 0


class IngestProvider(Protocol):
    def fetch_items(self, source: Source, timeout_seconds: int) -> list[NormalizedIngestItem]:
        raise NotImplementedError


class RSSIngestProvider:
    def fetch_items(self, source: Source, timeout_seconds: int) -> list[NormalizedIngestItem]:
        feed_url = str(
            (source.config or {}).get("feed_url") or source.external_account or source.url
        )
        if not feed_url:
            raise ValueError("rss source requires a feed URL before it can be fetched")
        articles = parse_feed(feed_url, timeout_seconds=timeout_seconds)
        return _clean_feed_items(
            [_map_feed_article(source, article) for article in articles],
            normalize_urls=not bool((source.config or {}).get("research_review_kind")),
            census=is_census_feed(source),
        )


class AccountFeedProvider:
    """Generic account-based provider backed by a configured feed URL plus field mapping."""

    def __init__(self, provider_name: str) -> None:
        self.provider_name = provider_name

    def fetch_items(self, source: Source, timeout_seconds: int) -> list[NormalizedIngestItem]:
        feed_url = str((source.config or {}).get("feed_url") or "")
        if not feed_url:
            raise ValueError(
                f"{self.provider_name} source requires config.feed_url before it can be fetched"
            )
        articles = parse_feed(feed_url, timeout_seconds=timeout_seconds)
        return [_map_feed_article(source, article) for article in articles]


def _clean_feed_items(
    items: list[NormalizedIngestItem], *, normalize_urls: bool = True, census: bool = False
) -> FeedItems:
    result = FeedItems()
    records, roots, identities = [], [], {}

    def root(index: int) -> int:
        while roots[index] != index:
            roots[index] = roots[roots[index]]
            index = roots[index]
        return index

    for item in items:
        url = canonical_article_url(item.url)
        title = clean_article_text(item.title)
        if not url or not title or title == "Untitled":
            result.cleaning_rejected += 1
            continue
        # Regulated-source eligibility must inspect the original URL, without normalization
        # accidentally making an otherwise disallowed release link eligible.
        if not normalize_urls:
            url = item.url
        external_id = (
            canonical_article_url(item.external_id) or item.external_id
            if normalize_urls
            else item.external_id
        )
        # Census publishes simultaneous indicators on shared landing pages.
        if census and (
            not valid_indicator(url, external_id) or external_id != item.raw_payload.get("id")
        ):
            result.cleaning_conflicts += 1
            continue
        metadata = dict(item.metadata)
        if url != item.url:
            metadata["original_url"] = item.url
        if external_id != item.external_id:
            metadata["original_provider_key"] = item.external_id
        cleaned = replace(
            item,
            url=url,
            external_id=external_id,
            title=title,
            body_text=clean_article_text(item.body_text) if item.body_text else None,
            author=clean_article_text(item.author) if item.author else None,
            metadata=metadata,
        )
        index = len(records)
        roots.append(index)
        records.append(
            {
                "title": cleaned.title,
                "text": cleaned.body_text or "",
                "published_at": cleaned.published_at,
                "updated_at": feed_update_time(item.raw_payload),
                "withdrawn": item.raw_payload.get("withdrawn") is True,
                "url": url,
                "provider_key": external_id,
                "raw_payload": item.raw_payload,
                "item": cleaned,
            }
        )
        keys = (("id", external_id),) if census else (("url", url), ("id", external_id))
        for key in keys:
            if key in identities:
                left, right = root(index), root(identities[key])
                roots[max(left, right)] = min(left, right)
            identities[key] = index
    groups: dict[int, list[dict]] = {}
    for index, record in enumerate(records):
        groups.setdefault(root(index), []).append(record)
    now = datetime.now(UTC)
    for group in groups.values():
        chosen = select_article_revision(group, now=now)
        if chosen is None:
            result.cleaning_conflicts += 1
            continue
        result.append(chosen["item"])
        result.cleaning_duplicates += len(group) - 1
    if result.cleaning_conflicts and not result:
        raise ConflictingFeedEntries("Conflicting feed entries have no reliable latest revision")
    return result


class AlphaVantageNewsProvider:
    def __init__(self, api_key: str = "") -> None:
        self.api_key = api_key

    def fetch_items(self, source: Source, timeout_seconds: int) -> list[NormalizedIngestItem]:
        config = dict(source.config or {})
        api_key = str(config.get("api_key") or self.api_key).strip()
        if not api_key:
            raise ValueError(
                "alpha_vantage source requires ALPHA_VANTAGE_API_KEY or config.api_key"
            )

        params = {
            "function": "NEWS_SENTIMENT",
            "apikey": api_key,
            "limit": int(config.get("limit") or config.get("max_items") or 50),
        }
        tickers = _csv_config(config, "tickers")
        topics = _csv_config(config, "topics")
        if tickers:
            params["tickers"] = ",".join(tickers)
        if topics:
            params["topics"] = ",".join(topics)
        if config.get("sort"):
            params["sort"] = str(config["sort"])
        if config.get("time_from"):
            params["time_from"] = str(config["time_from"])

        payload = _fetch_json(
            "https://www.alphavantage.co/query?" + urlencode(params),
            timeout_seconds,
        )
        items = payload.get("feed") if isinstance(payload, dict) else []
        if not isinstance(items, list):
            return []
        return [
            NormalizedIngestItem(
                external_id=str(item.get("url") or item.get("title") or ""),
                url=str(item.get("url") or ""),
                title=str(item.get("title") or "Untitled"),
                body_text=str(item.get("summary") or "") or None,
                published_at=_parse_alpha_vantage_time(item.get("time_published")),
                author=str(item.get("source") or "") or None,
                raw_payload=dict(item),
                provider=source.provider,
                account=source.external_account,
                metadata={
                    "source_id": source.id,
                    "provider_source": item.get("source"),
                    "topics": item.get("topics"),
                    "ticker_sentiment": item.get("ticker_sentiment"),
                },
            )
            for item in items
            if isinstance(item, dict) and item.get("url")
        ]


class FinnhubNewsProvider:
    def __init__(self, api_key: str = "") -> None:
        self.api_key = api_key

    def fetch_items(self, source: Source, timeout_seconds: int) -> list[NormalizedIngestItem]:
        config = dict(source.config or {})
        api_key = str(config.get("api_key") or self.api_key).strip()
        if not api_key:
            raise ValueError("finnhub source requires FINNHUB_API_KEY or config.api_key")

        symbol = str(config.get("symbol") or "").strip().upper()
        if symbol:
            endpoint = "https://finnhub.io/api/v1/company-news"
            params = {
                "symbol": symbol,
                "from": str(config.get("from") or _recent_date(days=7)),
                "to": str(config.get("to") or _recent_date(days=0)),
                "token": api_key,
            }
        else:
            endpoint = "https://finnhub.io/api/v1/news"
            params = {
                "category": str(config.get("category") or "general"),
                "token": api_key,
            }
        payload = _fetch_json(endpoint + "?" + urlencode(params), timeout_seconds)
        items = payload if isinstance(payload, list) else []
        return [
            NormalizedIngestItem(
                external_id=str(item.get("id") or item.get("url") or ""),
                url=str(item.get("url") or ""),
                title=str(item.get("headline") or "Untitled"),
                body_text=str(item.get("summary") or "") or None,
                published_at=_parse_unix_time(item.get("datetime")),
                author=str(item.get("source") or "") or None,
                raw_payload=dict(item),
                provider=source.provider,
                account=source.external_account,
                metadata={"source_id": source.id, "provider_source": item.get("source")},
            )
            for item in items
            if isinstance(item, dict) and item.get("url")
        ]


class PolygonNewsProvider:
    def __init__(self, api_key: str = "") -> None:
        self.api_key = api_key

    def fetch_items(self, source: Source, timeout_seconds: int) -> list[NormalizedIngestItem]:
        config = dict(source.config or {})
        api_key = str(config.get("api_key") or self.api_key).strip()
        if not api_key:
            raise ValueError("polygon source requires POLYGON_API_KEY or config.api_key")

        params = {
            "apiKey": api_key,
            "limit": int(config.get("limit") or config.get("max_items") or 50),
            "order": str(config.get("order") or "desc"),
            "sort": str(config.get("sort") or "published_utc"),
        }
        ticker = str(config.get("ticker") or source.external_account or "").strip().upper()
        if ticker:
            params["ticker"] = ticker
        payload = _fetch_json(
            "https://api.polygon.io/v2/reference/news?" + urlencode(params),
            timeout_seconds,
        )
        items = payload.get("results") if isinstance(payload, dict) else []
        if not isinstance(items, list):
            return []
        return [
            NormalizedIngestItem(
                external_id=str(item.get("id") or item.get("article_url") or ""),
                url=str(item.get("article_url") or ""),
                title=str(item.get("title") or "Untitled"),
                body_text=str(item.get("description") or "") or None,
                published_at=_parse_rfc3339(item.get("published_utc")),
                author=str(item.get("author") or item.get("publisher", {}).get("name") or "")
                or None,
                raw_payload=dict(item),
                provider=source.provider,
                account=source.external_account,
                metadata={
                    "source_id": source.id,
                    "publisher": item.get("publisher"),
                    "tickers": item.get("tickers"),
                    "insights": item.get("insights"),
                },
            )
            for item in items
            if isinstance(item, dict) and item.get("article_url")
        ]


class IngestProviderRegistry:
    def __init__(self, settings: Settings | None = None) -> None:
        self.providers: dict[str, IngestProvider] = {
            "rss": RSSIngestProvider(),
            "twitter": AccountFeedProvider("twitter"),
            "newsletter": AccountFeedProvider("newsletter"),
            "alpha_vantage": AlphaVantageNewsProvider(
                settings.alpha_vantage_api_key if settings else ""
            ),
            "finnhub": FinnhubNewsProvider(settings.finnhub_api_key if settings else ""),
            "polygon": PolygonNewsProvider(settings.polygon_api_key if settings else ""),
        }

    def get(self, provider: str) -> IngestProvider:
        normalized = provider.strip().lower()
        if normalized not in self.providers:
            raise ValueError(f"Unsupported source provider: {provider}")
        return self.providers[normalized]


def _map_feed_article(source: Source, article: FeedArticle) -> NormalizedIngestItem:
    raw_payload = article.raw_payload
    mapping = dict(source.field_mapping or {})
    url = _mapped_string(raw_payload, mapping.get("url_field")) or article.url
    title = _mapped_string(raw_payload, mapping.get("title_field")) or article.title
    body_text = _mapped_string(raw_payload, mapping.get("body_field")) or article.summary
    author = _mapped_string(raw_payload, mapping.get("author_field")) or article.author
    external_id = (
        _mapped_string(raw_payload, mapping.get("external_id_field"))
        or _mapped_string(raw_payload, "id")
        or url
    )
    return NormalizedIngestItem(
        external_id=external_id,
        url=url,
        title=title,
        body_text=body_text,
        published_at=article.published_at,
        author=author,
        raw_payload=raw_payload,
        provider=source.provider,
        account=source.external_account,
        metadata={"source_id": source.id},
    )


def _mapped_string(payload: dict, field_name: object) -> str | None:
    if not isinstance(field_name, str) or not field_name.strip():
        return None
    value = payload.get(field_name)
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return str(value)


def _fetch_json(url: str, timeout_seconds: int) -> object:
    request = Request(url, headers={"User-Agent": "news-agent/0.1 market-research"})
    with urlopen(request, timeout=timeout_seconds) as response:
        return json.loads(response.read().decode("utf-8"))


def _csv_config(config: dict, key: str) -> list[str]:
    value = config.get(key)
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return []


def _parse_alpha_vantage_time(value: object) -> datetime | None:
    if not value:
        return None
    text = str(value)
    try:
        return datetime.strptime(text, "%Y%m%dT%H%M%S")
    except ValueError:
        return None


def _parse_unix_time(value: object) -> datetime | None:
    if not isinstance(value, (str, bytes, bytearray, memoryview, SupportsFloat, SupportsIndex)):
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=UTC)
    except (TypeError, ValueError, OSError):
        return None


def _parse_rfc3339(value: object) -> datetime | None:
    if not value:
        return None
    text = str(value)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None


def _recent_date(*, days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).date().isoformat()
