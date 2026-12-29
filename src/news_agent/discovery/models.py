"""Discovery tables on the application metadata. No V2 table owns these rows."""

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

from news_agent.storage.models import Base

instant = DateTime(timezone=True)


def table(name: str, *columns) -> Table:
    return Table("discovery_" + name, Base.metadata, *columns)


def key(name: str = "id", parent: str | None = None) -> Column:
    return Column(
        name,
        Text,
        *([ForeignKey("discovery_" + parent + ".id")] if parent else []),
        primary_key=True,
    )


def col(name: str, kind=Text) -> Column:
    return Column(name, kind, nullable=False)


def generation(*, primary: bool = False) -> Column:
    return Column(
        "generation",
        BigInteger,
        ForeignKey("discovery_generations.id"),
        nullable=False,
        primary_key=primary,
    )


# Writers allocate this key under the same transaction-scoped advisory lock.
generations = table(
    "generations",
    Column("id", BigInteger, primary_key=True, autoincrement=False),
    col("known_at", instant),
    col("kind"),
)
companies = table("companies", key())
rosters = table(
    "rosters", key(), generation(), col("effective", instant), UniqueConstraint("effective")
)
members = table(
    "roster_members",
    key("roster", "rosters"),
    key("issuer", "companies"),
    col("ticker"),
    col("name"),
    col("aliases", JSONB),
    col("role"),
    col("industry"),
    col("exchange"),
    col("status"),
    col("parent"),
    UniqueConstraint("roster", "ticker"),
    CheckConstraint("exchange IN ('NASDAQ','NYSE')"),
    CheckConstraint("status IN ('verified','discovery_only')"),
)
policies = table(
    "source_policies",
    key(),
    col("source"),
    Column("roster", ForeignKey(rosters.c.id), nullable=False),
    Column("issuer", ForeignKey(companies.c.id)),
    col("publisher"),
    col("host"),
    col("path"),
    col("valid_from", instant),
    col("expires", instant),
    col("uses", JSONB),
    col("quote_limit", Integer),
    col("rights_ref"),
    col("enabled", Boolean),
    UniqueConstraint("source", "roster"),
    CheckConstraint("valid_from < expires AND quote_limit BETWEEN 0 AND 2000"),
)
bindings = table(
    "capture_sources",
    key("policy", "source_policies"),
    col("source_id", Integer),
    col("product"),
)
receipts = table(
    "capture_receipts",
    key("policy", "source_policies"),
    Column("observation", BigInteger, primary_key=True, autoincrement=False),
    generation(),
    col("status"),
)
intervals = table(
    "coverage_intervals",
    key("policy", "source_policies"),
    generation(primary=True),
    col("start_at", instant),
    col("end_at", instant),
    col("complete", Boolean),
    col("reason"),
    CheckConstraint("start_at < end_at"),
)
# Keep every successful and failed interval, including repaired gaps.

checkpoints = table(
    "checkpoints",
    key("policy", "source_policies"),
    key("job"),
    generation(),
    col("cursor"),
    col("complete", Boolean),
)
articles = table(
    "article_revisions",
    key(),
    generation(),
    Column("policy", ForeignKey(policies.c.id), nullable=False),
    col("provider_key"),
    col("revision", Integer),
    col("fingerprint"),
    col("origin"),
    col("url"),
    col("published_at", instant),
    col("observed_at", instant),
    col("precision"),
    col("imported", Boolean),
    Column("legacy_id", BigInteger),
    UniqueConstraint("policy", "provider_key", "revision"),
)
passages = table(
    "passages",
    key(),
    Column("article_id", ForeignKey(articles.c.id), nullable=False),
    col("field"),
    col("start_offset", Integer),
    col("end_offset", Integer),
    col("excerpt"),
    Column("embedding", Vector(1536)),
    Column("model", Text),
    Column("embedded_at", instant),
    CheckConstraint("start_offset >= 0 AND end_offset > start_offset"),
)
events = table(
    "event_revisions",
    key(),
    generation(),
    col("event"),
    col("revision", Integer),
    Column("previous", ForeignKey("discovery_event_revisions.id")),
    col("commitment"),
    col("validity"),
    col("family"),
    col("action"),
    col("product"),
    col("period"),
    col("attributes", JSONB),
    col("reason"),
    UniqueConstraint("event", "revision"),
    CheckConstraint("validity IN ('active','withdrawn')"),
)
evidence = table(
    "event_evidence",
    key("event_id", "event_revisions"),
    key("field"),
    key("passage", "passages"),
    key("stance"),
    col("extractor"),
)
participants = table(
    "event_companies", key("event_id", "event_revisions"), key("issuer", "companies"), key("role")
)
theme_writer = table(
    "theme_writer",
    Column("id", Integer, primary_key=True),
    Column("owner", Text, nullable=False, server_default="legacy"),
    Column("epoch", BigInteger, nullable=False, server_default="0"),
    CheckConstraint("id = 1"),
    CheckConstraint("owner IN ('legacy', 'discovery', 'paused')"),
    CheckConstraint("epoch >= 0"),
)
themes = table(
    "theme_revisions",
    key(),
    generation(),
    col("mechanism"),
    col("revision", Integer),
    col("status"),
    col("digest"),
    col("reason"),
    col("policy"),
    UniqueConstraint("mechanism", "revision"),
    CheckConstraint("status IN ('candidate','approved','suspended')"),
)
support = table(
    "theme_events",
    key("theme_id", "theme_revisions"),
    key("event_id", "event_revisions"),
    key("field"),
    key("stance"),
)
exposure = table(
    "theme_companies",
    key("theme_id", "theme_revisions"),
    key("issuer", "companies"),
    key("role"),
    key("event_id", "event_revisions"),
    col("field"),
    col("disclosed", Boolean),
    col("risk"),
    col("question"),
)
decisions = table(
    "decisions",
    key(),
    generation(),
    col("mechanism"),
    col("digest"),
    col("model"),
    col("vote", JSONB),
)
assessments = table(
    "assessments",
    key("event_id", "event_revisions"),
    generation(primary=True),
    col("policy"),
    col("materiality", Numeric(10, 8)),
    CheckConstraint("materiality BETWEEN 0 AND 3"),
)
reservations = table(
    "reservations",
    key(),
    col("ledger"),
    col("purpose"),
    col("maximum", Numeric(16, 8)),
    Column("actual", Numeric(16, 8)),
    col("status"),
    CheckConstraint("maximum > 0 AND (actual IS NULL OR actual >= 0)"),
)
actions = table(
    "owner_actions", key(), generation(), col("mechanism"), col("action"), col("version", Integer)
)
notices = table("notices", key("mechanism"), generation(), col("status"))
Index("ix_discovery_known", generations.c.known_at, generations.c.id)
Index("ix_discovery_event_generation", events.c.event, events.c.generation)
Index("ix_discovery_event_commitment", events.c.commitment)
Index("ix_discovery_support_event", support.c.event_id)
Index("ix_discovery_evidence_passage", evidence.c.passage)
Index("ix_discovery_passage_article", passages.c.article_id)
Index(
    "ix_discovery_passage_cosine",
    passages.c.embedding,
    postgresql_using="hnsw",
    postgresql_ops={"embedding": "vector_cosine_ops"},
)
Index("ix_discovery_theme_generation", themes.c.mechanism, themes.c.generation)
