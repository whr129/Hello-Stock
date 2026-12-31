"""Additive v2 records. Legacy research and user memory remain independent."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from news_agent.storage.models import Base


class UniverseVersion(Base):
    __tablename__ = "universe_versions"
    __table_args__ = (
        Index("uq_universe_active", "active", unique=True, postgresql_where=text("active")),
    )
    list_version: Mapped[str] = mapped_column(String(128), primary_key=True)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    source: Mapped[str] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    fingerprint: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UniverseMember(Base):
    __tablename__ = "universe_members"
    __table_args__ = (
        UniqueConstraint("list_version", "rank"),
        UniqueConstraint("list_version", "ticker"),
        CheckConstraint("rank > 0 AND rank <= 500"),
        CheckConstraint("market_cap > 0"),
    )
    list_version: Mapped[str] = mapped_column(
        ForeignKey("universe_versions.list_version"), primary_key=True
    )
    issuer_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    rank: Mapped[int] = mapped_column(Integer)
    ticker: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(255))
    industry: Mapped[str] = mapped_column(String(128))
    market_cap: Mapped[Decimal] = mapped_column(Numeric(24, 2))
    aliases: Mapped[list[str]] = mapped_column(JSONB, default=list)
    valuation_date: Mapped[date] = mapped_column(Date)
    market_entity_id: Mapped[int | None] = mapped_column(
        ForeignKey("market_entities.id", ondelete="SET NULL")
    )


class RegistryVersion(Base):
    """One immutable list per change. Each edit takes effect prospectively."""

    __tablename__ = "company_registry"
    id: Mapped[int] = mapped_column(primary_key=True)
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    members: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class MarketObservation(Base):
    __tablename__ = "market_observations"
    __table_args__ = (
        UniqueConstraint("source_identity", "provider_key", "revision"),
        CheckConstraint("revision > 0"),
        Index("ix_observations_known", "observed_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id", ondelete="SET NULL"))
    source_identity: Mapped[str] = mapped_column(String(255))
    provider_key: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer)
    fingerprint: Mapped[str] = mapped_column(String(64))
    article_id: Mapped[int | None] = mapped_column(ForeignKey("articles.id", ondelete="SET NULL"))
    article_revision: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    excerpt: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    origin: Mapped[str] = mapped_column(String(255))
    public: Mapped[bool] = mapped_column(Boolean, default=False)
    eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536))
    embedding_model: Mapped[str | None] = mapped_column(String(128))


class ArticleReading(Base):
    """Private publisher receipts. A headline remains an unverified discovery link."""

    __tablename__ = "article_readings"
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("market_observations.id", ondelete="CASCADE"), primary_key=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(48))
    receipt: Mapped[dict[str, Any]] = mapped_column(JSONB)


class SourceCursor(Base):
    __tablename__ = "source_cursors"
    source_identity: Mapped[str] = mapped_column(String(255), primary_key=True)
    cursor: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EventRevision(Base):
    __tablename__ = "event_revisions"
    __table_args__ = (
        UniqueConstraint("event_key", "revision"),
        CheckConstraint("revision > 0"),
        Index("ix_events_known", "known_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    event_key: Mapped[str] = mapped_column(String(255))
    revision: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(64))
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="active")
    prior_revision_id: Mapped[int | None] = mapped_column(ForeignKey("event_revisions.id"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class EventEvidence(Base):
    __tablename__ = "event_evidence"
    event_revision_id: Mapped[int] = mapped_column(
        ForeignKey("event_revisions.id"), primary_key=True
    )
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("market_observations.id"), primary_key=True
    )
    relationship: Mapped[str] = mapped_column(String(32), default="supports")
    passage: Mapped[str | None] = mapped_column(Text)


class EventIssuer(Base):
    __tablename__ = "event_issuers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["event_revision_id", "observation_id"],
            ["event_evidence.event_revision_id", "event_evidence.observation_id"],
        ),
    )
    event_revision_id: Mapped[int] = mapped_column(
        ForeignKey("event_revisions.id"), primary_key=True
    )
    issuer_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    observation_id: Mapped[int] = mapped_column(Integer)
    relationship: Mapped[str] = mapped_column(String(32), default="direct")


class EventAssessment(Base):
    __tablename__ = "event_assessments"
    __table_args__ = (
        UniqueConstraint("id", "event_revision_id"),
        UniqueConstraint(
            "event_revision_id",
            "input_digest",
            "provider",
            "model",
            "prompt_version",
            name="uq_event_assessment_input",
        ),
        CheckConstraint("materiality IS NULL OR (materiality >= 0 AND materiality <= 3)"),
        CheckConstraint("reserved_usd >= 0 AND cost_usd >= 0"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    event_revision_id: Mapped[int] = mapped_column(ForeignKey("event_revisions.id"))
    input_digest: Mapped[str] = mapped_column(String(128))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))
    prompt_version: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32))
    probabilities: Mapped[list[float]] = mapped_column(JSONB, default=list)
    materiality: Mapped[Decimal | None] = mapped_column(Numeric(8, 6))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    assessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    request_id: Mapped[str | None] = mapped_column(String(255))
    budget_period: Mapped[str | None] = mapped_column(String(7))
    last_error: Mapped[str | None] = mapped_column(Text)
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(18, 8), default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(18, 8), default=0)
    input_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class ResearchBudget(Base):
    __tablename__ = "research_budgets"
    __table_args__ = (CheckConstraint("spent_usd >= 0 AND reserved_usd >= 0"),)
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(32), primary_key=True)
    spent_usd: Mapped[Decimal] = mapped_column(Numeric(18, 8), default=0)
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(18, 8), default=0)


class Theme(Base):
    __tablename__ = "themes"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    definition: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="candidate")
    aliases: Mapped[list[str]] = mapped_column(JSONB, default=list)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1536))
    embedding_model: Mapped[str | None] = mapped_column(String(128))
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ThemeCompany(Base):
    __tablename__ = "theme_companies"
    __table_args__ = (
        ForeignKeyConstraint(["theme_id", "theme_version"], ["themes.id", "themes.version"]),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    theme_id: Mapped[str] = mapped_column(String(128))
    theme_version: Mapped[int] = mapped_column(Integer)
    issuer_id: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(128))
    observation_id: Mapped[int] = mapped_column(ForeignKey("market_observations.id"))
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ThemeEvent(Base):
    __tablename__ = "theme_events"
    __table_args__ = (
        ForeignKeyConstraint(["theme_id", "theme_version"], ["themes.id", "themes.version"]),
    )
    theme_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    theme_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_revision_id: Mapped[int] = mapped_column(
        ForeignKey("event_revisions.id"), primary_key=True
    )
    observation_id: Mapped[int] = mapped_column(ForeignKey("market_observations.id"))
    passage: Mapped[str] = mapped_column(Text)


class ProjectionRun(Base):
    __tablename__ = "projection_runs"
    __table_args__ = (
        Index(
            "uq_projection_publication",
            "cutoff",
            "score_version",
            text("coalesce(previous_run_id, 0)"),
            unique=True,
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    list_version: Mapped[str] = mapped_column(ForeignKey("universe_versions.list_version"))
    previous_run_id: Mapped[int | None] = mapped_column(ForeignKey("projection_runs.id"))
    score_version: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="building")
    coverage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunItem(Base):
    __tablename__ = "run_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assessment_id", "event_revision_id"],
            ["event_assessments.id", "event_assessments.event_revision_id"],
        ),
    )
    run_id: Mapped[int] = mapped_column(ForeignKey("projection_runs.id"), primary_key=True)
    event_revision_id: Mapped[int] = mapped_column(
        ForeignKey("event_revisions.id"), primary_key=True
    )
    assessment_id: Mapped[int | None] = mapped_column(ForeignKey("event_assessments.id"))
    evidence_ids: Mapped[list[int]] = mapped_column(JSONB, default=list)
    issuer_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class ThemeSnapshot(Base):
    __tablename__ = "theme_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(["theme_id", "theme_version"], ["themes.id", "themes.version"]),
    )
    run_id: Mapped[int] = mapped_column(ForeignKey("projection_runs.id"), primary_key=True)
    theme_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    theme_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    window: Mapped[str] = mapped_column(String(32), primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
