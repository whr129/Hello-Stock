from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MARKET_RESEARCH_SECTOR_CONFIG: str = (
    '{"AI":["ai","artificial intelligence","generative ai","foundation model",'
    '"large language model","llm"],'
    '"AI infrastructure":["ai infrastructure","gpu","accelerator","data center",'
    '"datacenter","ai server","inference","training cluster"],'
    '"semiconductors":["semiconductor","semiconductors","chip","chips","foundry",'
    '"wafer","fab","advanced packaging"],'
    '"memory chips":["hbm","dram","nand","memory chip","memory demand"],'
    '"cloud capex":["cloud capex","capital expenditure","hyperscaler","cloud spending"],'
    '"rates":["fed","treasury yield","rate cut","rate hike","inflation","cpi"],'
    '"regional banks":["regional bank","deposit","commercial real estate"],'
    '"energy supply":["oil","natural gas","opec","lng","energy supply"],'
    '"obesity drugs":["glp-1","obesity","weight loss drug"],'
    '"defense spending":["defense","missile","military contract","geopolitical"]}'
)
DEFAULT_MARKET_ENTITY_ALIASES_JSON: str = (
    '{"NVDA":["nvidia","nvidia corp","nvidia corporation","英伟达"],'
    '"AMD":["amd","advanced micro devices"],'
    '"MU":["micron","micron technology"],'
    '"MSFT":["microsoft"],'
    '"GOOGL":["google","alphabet"],'
    '"AMZN":["amazon","amazon.com"],'
    '"META":["meta","facebook","meta platforms"],'
    '"AVGO":["broadcom"],'
    '"TSM":["tsmc","taiwan semiconductor"],'
    '"AAPL":["apple"],'
    '"ORCL":["oracle"],'
    '"PLTR":["palantir"],'
    '"LLY":["eli lilly"],'
    '"TSLA":["tesla"]}'
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    telegram_owner_user_id: int = Field(default=0, alias="TELEGRAM_OWNER_USER_ID", ge=0)
    telegram_bot_token: str = Field(default="", alias="TELEGRAM_BOT_TOKEN", repr=False)
    database_url: str = Field(
        default="postgresql+asyncpg://news_agent:news_agent@localhost:5432/news_agent",
        alias="DATABASE_URL",
        repr=False,
    )
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY", repr=False)
    openrouter_api_key: SecretStr = Field(
        default=SecretStr(""), alias="OPENROUTER_API_KEY", repr=False
    )
    harness_config_file: str = Field(default="", alias="HARNESS_CONFIG_FILE")
    v2_feedback_enabled: bool = Field(default=False, alias="V2_FEEDBACK_ENABLED")
    v2_telegram_enabled: bool = Field(default=False, alias="V2_TELEGRAM_ENABLED")
    v2_reports_enabled: bool = Field(default=False, alias="V2_REPORTS_ENABLED")
    v2_mcp_token: SecretStr = Field(default=SecretStr(""), alias="V2_MCP_TOKEN")
    telegram_research_token: SecretStr = Field(
        default=SecretStr(""), alias="TELEGRAM_RESEARCH_MCP_TOKEN"
    )
    v2_mcp_url: Literal["http://127.0.0.1:8000/mcp", "http://research-mcp:8000/mcp"] = Field(
        default="http://127.0.0.1:8000/mcp", alias="V2_MCP_URL"
    )
    change_capture_enabled: bool = Field(default=False, alias="CHANGE_CAPTURE_ENABLED")
    issuer_feeds_enabled: bool = Field(default=False, alias="ISSUER_FEEDS_ENABLED")
    theme_discovery_mode: Literal["off", "observe", "publish"] = Field(
        default="off", alias="THEME_DISCOVERY_MODE"
    )
    discovery_mode: Literal["off", "capture", "shadow", "private"] = Field(
        default="off", alias="DISCOVERY_MODE"
    )
    discovery_capture_roster: str = Field(default="", alias="DISCOVERY_CAPTURE_ROSTER")
    discovery_pool_ranking: Literal["B", "B2"] = Field(default="B", alias="DISCOVERY_POOL_RANKING")
    headline_review_launch_json: str = Field(
        default="", alias="HEADLINE_REVIEW_LAUNCH_JSON", repr=False
    )
    article_reading_launch_json: str = Field(
        default="", alias="ARTICLE_READING_LAUNCH_JSON", repr=False
    )
    discovery_writer_epoch: int | None = Field(default=None, ge=1, alias="DISCOVERY_WRITER_EPOCH")
    discovery_ranking_launch_json: str = Field(
        default="", alias="DISCOVERY_RANKING_LAUNCH_JSON", repr=False
    )
    discovery_approval_launch_json: str = Field(
        default="", alias="DISCOVERY_APPROVAL_LAUNCH_JSON", repr=False
    )
    # Unset preserves the pre-handoff Telegram visibility policy.
    v2_theme_reads_enabled: bool | None = Field(default=None, alias="V2_THEME_READS_ENABLED")
    research_decisions_enabled: bool = Field(default=False, alias="RESEARCH_DECISIONS_ENABLED")
    research_monthly_budget_usd: float = Field(
        default=0, ge=0, allow_inf_nan=False, alias="RESEARCH_MONTHLY_BUDGET_USD"
    )
    research_request_reserve_usd: float = Field(
        default=0.05, gt=0, allow_inf_nan=False, alias="RESEARCH_REQUEST_RESERVE_USD"
    )
    market_alert_strict_sources: bool = Field(default=True, alias="MARKET_ALERT_STRICT_SOURCES")
    market_alerts_enabled: bool = Field(default=False, alias="MARKET_ALERTS_ENABLED")
    market_alert_shadow_mode: bool = Field(default=True, alias="MARKET_ALERT_SHADOW_MODE")
    market_alert_decision_provider: Literal["jev", "openai"] = Field(
        default="jev", alias="MARKET_ALERT_DECISION_PROVIDER"
    )
    market_alert_chat_id: int = Field(default=0, alias="MARKET_ALERT_CHAT_ID")
    market_alert_poll_seconds: int = Field(default=60, ge=10, alias="MARKET_ALERT_POLL_SECONDS")
    market_alert_dispatch_seconds: int = Field(
        default=5, ge=1, alias="MARKET_ALERT_DISPATCH_SECONDS"
    )
    market_alert_max_age_minutes: int = Field(
        default=30, ge=1, alias="MARKET_ALERT_MAX_AGE_MINUTES"
    )
    market_alert_min_confidence: float = Field(
        default=0.70, ge=0, le=1, alias="MARKET_ALERT_MIN_CONFIDENCE"
    )
    market_alert_cooldown_minutes: int = Field(
        default=60, ge=0, alias="MARKET_ALERT_COOLDOWN_MINUTES"
    )
    market_alert_max_per_hour: int = Field(default=5, ge=1, alias="MARKET_ALERT_MAX_PER_HOUR")
    market_alert_concurrency: int = Field(default=4, ge=1, le=32, alias="MARKET_ALERT_CONCURRENCY")
    market_alert_max_attempts: int = Field(default=3, ge=1, le=5, alias="MARKET_ALERT_MAX_ATTEMPTS")
    market_alert_lease_seconds: int = Field(default=120, ge=30, alias="MARKET_ALERT_LEASE_SECONDS")
    market_alert_quiet_start: str = Field(default="", alias="MARKET_ALERT_QUIET_START")
    market_alert_quiet_end: str = Field(default="", alias="MARKET_ALERT_QUIET_END")
    market_alert_timezone: str = Field(default="America/Toronto", alias="MARKET_ALERT_TIMEZONE")
    market_alert_critical_override: bool = Field(
        default=True, alias="MARKET_ALERT_CRITICAL_OVERRIDE"
    )
    jev_model: str = Field(default="typesafe/jev-1.14", alias="JEV_MODEL")
    jev_timeout_seconds: int = Field(default=15, ge=1, le=60, alias="JEV_TIMEOUT_SECONDS")
    jev_monthly_budget_usd: float = Field(default=5, ge=0, alias="JEV_MONTHLY_BUDGET_USD")
    jev_request_reserve_usd: float = Field(
        default=0.025, ge=0.001, alias="JEV_REQUEST_RESERVE_USD"
    )
    sentiment_min_stories: int = Field(default=5, ge=2, alias="SENTIMENT_MIN_STORIES")
    sentiment_min_sources: int = Field(default=2, ge=2, alias="SENTIMENT_MIN_SOURCES")
    sentiment_change_threshold: float = Field(
        default=0.4, gt=0, le=2, alias="SENTIMENT_CHANGE_THRESHOLD"
    )
    source_disable_unauthorized: bool = Field(default=True, alias="SOURCE_DISABLE_UNAUTHORIZED")
    openai_model: str = Field(default="gpt-4.1-mini", alias="OPENAI_MODEL")
    general_search_model: str = Field(default="", alias="GENERAL_SEARCH_MODEL")
    general_search_max_sources: int = Field(default=5, alias="GENERAL_SEARCH_MAX_SOURCES")
    general_search_timeout_seconds: int = Field(default=30, alias="GENERAL_SEARCH_TIMEOUT_SECONDS")
    main_agent_model: str = Field(default="", alias="MAIN_AGENT_MODEL")
    main_agent_max_tool_iterations: int = Field(
        default=5,
        alias="MAIN_AGENT_MAX_TOOL_ITERATIONS",
    )
    research_web_enabled: bool = Field(default=False, alias="RESEARCH_WEB_ENABLED")
    research_web_model: str = Field(default="", alias="RESEARCH_WEB_MODEL")
    research_web_max_companies: int = Field(default=3, alias="RESEARCH_WEB_MAX_COMPANIES")
    research_web_concurrency: int = Field(default=3, alias="RESEARCH_WEB_CONCURRENCY")
    research_web_max_queries_per_company: int = Field(
        default=3,
        alias="RESEARCH_WEB_MAX_QUERIES_PER_COMPANY",
    )
    research_web_max_sources_per_company: int = Field(
        default=6,
        alias="RESEARCH_WEB_MAX_SOURCES_PER_COMPANY",
    )
    research_web_company_timeout_seconds: int = Field(
        default=25,
        alias="RESEARCH_WEB_COMPANY_TIMEOUT_SECONDS",
    )
    research_web_total_timeout_seconds: int = Field(
        default=60,
        alias="RESEARCH_WEB_TOTAL_TIMEOUT_SECONDS",
    )
    research_web_max_retries: int = Field(default=1, alias="RESEARCH_WEB_MAX_RETRIES")
    research_web_news_lookback_days: int = Field(
        default=7,
        alias="RESEARCH_WEB_NEWS_LOOKBACK_DAYS",
    )
    answer_reflection_enabled: bool = Field(default=True, alias="ANSWER_REFLECTION_ENABLED")
    answer_reflection_max_retries: int = Field(default=1, alias="ANSWER_REFLECTION_MAX_RETRIES")
    runtime_alert_telegram_chat_id: int = Field(default=0, alias="RUNTIME_ALERT_TELEGRAM_CHAT_ID")
    runtime_retention_days: int = Field(default=30, alias="RUNTIME_RETENTION_DAYS")
    runtime_poll_retention_days: int = Field(default=7, ge=1, alias="RUNTIME_POLL_RETENTION_DAYS")
    runtime_poll_rollup_days: int = Field(default=90, ge=1, alias="RUNTIME_POLL_ROLLUP_DAYS")
    runtime_poll_cleanup_batch: int = Field(
        default=5000, ge=1, le=50000, alias="RUNTIME_POLL_CLEANUP_BATCH"
    )

    embedding_model: str = Field(default="text-embedding-3-small", alias="EMBEDDING_MODEL")
    news_fetch_interval_seconds: int = Field(default=900, alias="NEWS_FETCH_INTERVAL_SECONDS")
    rss_fetch_timeout_seconds: int = Field(default=15, alias="RSS_FETCH_TIMEOUT_SECONDS")
    market_fetch_timeout_seconds: int = Field(default=20, alias="MARKET_FETCH_TIMEOUT_SECONDS")
    llm_timeout_seconds: int = Field(default=30, alias="LLM_TIMEOUT_SECONDS")
    financial_advice_terms: str = Field(
        default="you should buy,you should sell,guaranteed,risk-free,sure profit",
        alias="FINANCIAL_ADVICE_TERMS",
    )
    market_impact_allowed_categories: str = Field(
        default="tech,macro,policy,regulatory,earnings,filings,finance,markets",
        alias="MARKET_IMPACT_ALLOWED_CATEGORIES",
    )
    market_impact_keywords: str = Field(
        default=(
            "AI,semiconductor,semiconductors,rates,CPI,tariff,tariffs,sanction,sanctions,"
            "earnings,M&A,guidance,capex,"
            "regulation,acquisition,merger,antitrust,bank,bond,company,economy,"
            "export control,fed,filing,forecast,inflation,IPO,market,nasdaq,profit,"
            "revenue,sales,shares,stock,treasury"
        ),
        alias="MARKET_IMPACT_KEYWORDS",
    )
    market_impact_reject_terms: str = Field(
        default=(
            "box office,celebrity,concert,credit card points,fashion,inherited a house,"
            "inherited house,money moves,movie review,personal finance,recipe,restaurant,"
            "sports,tournament,travel tips,tv show,weather forecast"
        ),
        alias="MARKET_IMPACT_REJECT_TERMS",
    )
    market_impact_minimum_confidence: float = Field(
        default=0.8,
        alias="MARKET_IMPACT_MINIMUM_CONFIDENCE",
    )
    llm_market_impact_classification_enabled: bool = Field(
        default=False,
        alias="LLM_MARKET_IMPACT_CLASSIFICATION_ENABLED",
    )
    llm_market_impact_classification_threshold: float = Field(
        default=0.8,
        alias="LLM_MARKET_IMPACT_CLASSIFICATION_THRESHOLD",
    )
    scheduler_tick_seconds: int = Field(default=60, alias="SCHEDULER_TICK_SECONDS")
    market_price_pipeline_interval_seconds: int = Field(
        default=0, ge=0,
        alias="MARKET_PRICE_PIPELINE_INTERVAL_SECONDS",
    )
    breaking_resources_pipeline_interval_seconds: int = Field(
        default=1800,
        alias="BREAKING_RESOURCES_PIPELINE_INTERVAL_SECONDS",
    )
    daily_resources_pipeline_interval_seconds: int = Field(
        default=86400,
        alias="DAILY_RESOURCES_PIPELINE_INTERVAL_SECONDS",
    )
    article_retention_days: int = Field(default=30, alias="ARTICLE_RETENTION_DAYS")
    snapshot_retention_days: int = Field(default=30, alias="SNAPSHOT_RETENTION_DAYS")
    market_universe_symbols: str = Field(
        default=(
            "NVDA,MSFT,AAPL,GOOGL,AMZN,META,AVGO,AMD,MU,TSM,LRCX,KLAC,ORCL,PLTR,"
            "JPM,BAC,GS,MS,V,MA,BRK-B,"
            "LLY,UNH,JNJ,MRK,ABBV,ISRG,TMO,"
            "TSLA,HD,WMT,COST,MCD,NKE,DIS,NFLX,"
            "XOM,CVX,SLB,GE,CAT,DE,RTX,LMT,NEM,LIN,"
            "NEE,SO,TMUS,AMT"
        ),
        alias="MARKET_UNIVERSE_SYMBOLS",
    )
    market_research_sector_config: str = Field(
        default=DEFAULT_MARKET_RESEARCH_SECTOR_CONFIG,
        alias="MARKET_RESEARCH_SECTOR_CONFIG",
    )
    market_research_theme_config: str = Field(default="", alias="MARKET_RESEARCH_THEME_CONFIG")
    market_research_blocked_tickers: str = Field(
        default="AI,CEO,CFO,CPA,ETF,GDP,HBM,IPO,LLC,SEC,THIS,USA",
        alias="MARKET_RESEARCH_BLOCKED_TICKERS",
    )
    market_research_allowed_single_letter_tickers: str = Field(
        default="",
        alias="MARKET_RESEARCH_ALLOWED_SINGLE_LETTER_TICKERS",
    )
    market_research_non_entity_terms: str = Field(
        default="this,that,there,here,said,will,with,from,into,over,under",
        alias="MARKET_RESEARCH_NON_ENTITY_TERMS",
    )
    market_entity_aliases_json: str = Field(
        default=DEFAULT_MARKET_ENTITY_ALIASES_JSON,
        alias="MARKET_ENTITY_ALIASES_JSON",
    )
    source_default_fetch_interval_seconds: int = Field(
        default=900,
        alias="SOURCE_DEFAULT_FETCH_INTERVAL_SECONDS",
    )
    default_sources_json: str = Field(default="", alias="DEFAULT_SOURCES_JSON")
    default_source_pack_enabled: bool = Field(default=True, alias="DEFAULT_SOURCE_PACK_ENABLED")
    source_max_items_per_fetch: int = Field(default=50, alias="SOURCE_MAX_ITEMS_PER_FETCH")
    source_max_item_age_hours: int = Field(default=72, alias="SOURCE_MAX_ITEM_AGE_HOURS")
    source_excluded_names: str = Field(default="Reuters", alias="SOURCE_EXCLUDED_NAMES")
    source_fetch_max_attempts: int = Field(default=3, alias="SOURCE_FETCH_MAX_ATTEMPTS")
    source_fetch_retry_backoff_seconds: int = Field(
        default=2,
        alias="SOURCE_FETCH_RETRY_BACKOFF_SECONDS",
    )
    alpha_vantage_api_key: str = Field(default="", alias="ALPHA_VANTAGE_API_KEY", repr=False)
    finnhub_api_key: str = Field(default="", alias="FINNHUB_API_KEY", repr=False)
    polygon_api_key: str = Field(default="", alias="POLYGON_API_KEY", repr=False)
    market_fetch_max_attempts: int = Field(default=2, alias="MARKET_FETCH_MAX_ATTEMPTS")
    market_fetch_retry_backoff_seconds: int = Field(
        default=2,
        alias="MARKET_FETCH_RETRY_BACKOFF_SECONDS",
    )
    daily_research_report_enabled: bool = Field(
        default=False, alias="DAILY_RESEARCH_REPORT_ENABLED"
    )
    daily_research_report_time: str = Field(
        default="18:00",
        pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$",
        alias="DAILY_RESEARCH_REPORT_TIME",
    )
    daily_research_report_timezone: str = Field(
        default="America/Toronto", alias="DAILY_RESEARCH_REPORT_TIMEZONE"
    )
    daily_research_report_chat_id: int = Field(default=0, alias="DAILY_RESEARCH_REPORT_CHAT_ID")
    daily_research_report_max_candidates: int = Field(
        default=3, ge=1, le=10, alias="DAILY_RESEARCH_REPORT_MAX_CANDIDATES"
    )
    daily_research_report_max_attempts: int = Field(
        default=3, ge=1, alias="DAILY_RESEARCH_REPORT_MAX_ATTEMPTS"
    )
    daily_research_report_retry_seconds: int = Field(
        default=300, ge=1, alias="DAILY_RESEARCH_REPORT_RETRY_SECONDS"
    )
    signal_retention_days: int = Field(default=30, alias="SIGNAL_RETENTION_DAYS")
    signal_alert_threshold: float = Field(default=75.0, alias="SIGNAL_ALERT_THRESHOLD")
    source_health_min_score: float = Field(default=35.0, alias="SOURCE_HEALTH_MIN_SCORE")
    signal_min_strong_evidence_sources: int = Field(
        default=2,
        alias="SIGNAL_MIN_STRONG_EVIDENCE_SOURCES",
    )
    signal_allow_developing_default: bool = Field(
        default=False,
        alias="SIGNAL_ALLOW_DEVELOPING_DEFAULT",
    )
    evidence_link_recheck_hours: int = Field(default=24, alias="EVIDENCE_LINK_RECHECK_HOURS")
    research_report_max_evidence_items: int = Field(
        default=3,
        alias="RESEARCH_REPORT_MAX_EVIDENCE_ITEMS",
    )
    signal_weight_mention_velocity: float = Field(
        default=1.0, alias="SIGNAL_WEIGHT_MENTION_VELOCITY"
    )
    signal_weight_source_diversity: float = Field(
        default=1.0, alias="SIGNAL_WEIGHT_SOURCE_DIVERSITY"
    )
    signal_weight_recency: float = Field(default=1.0, alias="SIGNAL_WEIGHT_RECENCY")
    signal_weight_semantic_similarity: float = Field(
        default=1.0, alias="SIGNAL_WEIGHT_SEMANTIC_SIMILARITY"
    )
    signal_weight_price_momentum: float = Field(default=1.0, alias="SIGNAL_WEIGHT_PRICE_MOMENTUM")
    signal_weight_volume: float = Field(default=1.0, alias="SIGNAL_WEIGHT_VOLUME")
    signal_weight_theme_persistence: float = Field(
        default=1.0, alias="SIGNAL_WEIGHT_THEME_PERSISTENCE"
    )
    signal_weight_trust: float = Field(default=1.0, alias="SIGNAL_WEIGHT_TRUST")
    signal_weight_evidence_quality: float = Field(
        default=1.25,
        alias="SIGNAL_WEIGHT_EVIDENCE_QUALITY",
    )
    signal_weight_novelty: float = Field(default=0.75, alias="SIGNAL_WEIGHT_NOVELTY")
    llm_mention_extraction_enabled: bool = Field(
        default=False, alias="LLM_MENTION_EXTRACTION_ENABLED"
    )
    job_run_retention_days: int = Field(default=30, alias="JOB_RUN_RETENTION_DAYS")
    short_term_memory_window_size: int = Field(default=20, alias="SHORT_TERM_MEMORY_WINDOW_SIZE")
    short_term_memory_expiry_minutes: int = Field(
        default=43200,
        alias="SHORT_TERM_MEMORY_EXPIRY_MINUTES",
    )
    conversation_event_retention_days: int = Field(
        default=30,
        alias="CONVERSATION_EVENT_RETENTION_DAYS",
    )
    long_term_memory_batch_size: int = Field(default=20, alias="LONG_TERM_MEMORY_BATCH_SIZE")
    long_term_memory_top_k: int = Field(default=5, alias="LONG_TERM_MEMORY_TOP_K")
    memory_candidates_per_batch: int = Field(default=6, alias="MEMORY_CANDIDATES_PER_BATCH")
    memory_job_max_retries: int = Field(default=3, alias="MEMORY_JOB_MAX_RETRIES")
    eval_llm_enabled: bool = Field(default=False, alias="EVAL_LLM_ENABLED")
    eval_model: str = Field(default="", alias="EVAL_MODEL")
    eval_max_cases: int = Field(default=50, alias="EVAL_MAX_CASES")
    eval_output_path: str = Field(default="reports/eval", alias="EVAL_OUTPUT_PATH")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    def require_legacy_theme_writer(self) -> None:
        if self.discovery_mode not in {"off", "capture"}:
            raise ValueError(
                "Legacy theme writes and manual approvals require DISCOVERY_MODE=off or capture. "
                "Set THEME_DISCOVERY_MODE=off before shadow or private discovery."
            )

    @model_validator(mode="after")
    def validate_theme_modes(self) -> "Settings":
        if self.theme_discovery_mode != "off":
            self.require_legacy_theme_writer()
        if self.discovery_capture_roster and (
            self.discovery_mode == "off"
            or not self.change_capture_enabled
            or not self.issuer_feeds_enabled
        ):
            raise ValueError("Discovery capture requires a discovery mode and V2 issuer capture")
        if (
            self.discovery_capture_roster
            and self.discovery_mode in {"shadow", "private"}
            and self.discovery_writer_epoch is None
        ):
            raise ValueError("Discovery worker requires an explicit writer epoch after cutover")
        if self.discovery_approval_launch_json and (
            self.discovery_mode != "private"
            or not self.discovery_capture_roster
            or not self.openai_api_key
        ):
            raise ValueError("Approval requires the private issuer writer and provider access")
        return self

    @model_validator(mode="after")
    def validate_poll_retention(self) -> "Settings":
        if self.runtime_poll_rollup_days < self.runtime_poll_retention_days:
            raise ValueError("Poll rollup retention must cover detailed poll retention")
        return self

    @field_validator("daily_research_report_timezone", "market_alert_timezone")
    @classmethod
    def validate_report_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use an IANA timezone such as America/Toronto or UTC") from exc
        return value

    @field_validator("market_alert_quiet_start", "market_alert_quiet_end")
    @classmethod
    def validate_quiet_time(cls, value: str) -> str:
        if not value:
            return value
        import re

        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("Use HH:MM or an empty string")
        return value

    @property
    def chat_model(self) -> str:
        # Older deployments set MAIN_AGENT_MODEL to an empty string.
        return self.main_agent_model.strip() or "gpt-6-luna"

    @property
    def sync_database_url(self) -> str:
        return self.database_url.replace("+asyncpg", "+psycopg")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.harness_config_file:
        from news_agent.harness.config import load_harness_config
        from news_agent.harness.service import effective_settings

        settings = effective_settings(
            settings, load_harness_config(settings.harness_config_file), None,
        )
    return settings
