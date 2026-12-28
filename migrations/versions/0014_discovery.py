"""Add isolated discovery evidence and permissions

Revision ID: 0014_discovery
Revises: 0013_source_poll_health
Create Date: 2026-12-28 06:49:54.402349
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0014_discovery"
down_revision: str | None = "0013_source_poll_health"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "discovery_companies",
        sa.Column("id", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "discovery_generations",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("known_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_discovery_known", "discovery_generations", ["known_at", "id"], unique=False)
    op.create_table(
        "discovery_reservations",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("ledger", sa.Text(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("maximum", sa.Numeric(precision=16, scale=8), nullable=False),
        sa.Column("actual", sa.Numeric(precision=16, scale=8), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.CheckConstraint("maximum > 0 AND (actual IS NULL OR actual >= 0)"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "discovery_decisions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("mechanism", sa.Text(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("vote", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "discovery_event_revisions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("event", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("previous", sa.Text(), nullable=True),
        sa.Column("commitment", sa.Text(), nullable=False),
        sa.Column("validity", sa.Text(), nullable=False),
        sa.Column("family", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("product", sa.Text(), nullable=False),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("attributes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.CheckConstraint("validity IN ('active','withdrawn')"),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.ForeignKeyConstraint(
            ["previous"],
            ["discovery_event_revisions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event", "revision"),
    )
    op.create_index(
        "ix_discovery_event_commitment", "discovery_event_revisions", ["commitment"], unique=False
    )
    op.create_index(
        "ix_discovery_event_generation",
        "discovery_event_revisions",
        ["event", "generation"],
        unique=False,
    )
    op.create_table(
        "discovery_notices",
        sa.Column("mechanism", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.PrimaryKeyConstraint("mechanism"),
    )
    op.create_table(
        "discovery_owner_actions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("mechanism", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "discovery_rosters",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("effective", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("effective"),
    )
    op.create_table(
        "discovery_theme_revisions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("mechanism", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("policy", sa.Text(), nullable=False),
        sa.CheckConstraint("status IN ('candidate','approved','suspended')"),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mechanism", "revision"),
    )
    op.create_index(
        "ix_discovery_theme_generation",
        "discovery_theme_revisions",
        ["mechanism", "generation"],
        unique=False,
    )
    op.create_table(
        "discovery_event_companies",
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["discovery_event_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["issuer"],
            ["discovery_companies.id"],
        ),
        sa.PrimaryKeyConstraint("event_id", "issuer", "role"),
    )
    op.create_table(
        "discovery_roster_members",
        sa.Column("roster", sa.Text(), nullable=False),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("ticker", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("aliases", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("industry", sa.Text(), nullable=False),
        sa.Column("exchange", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("parent", sa.Text(), nullable=False),
        sa.CheckConstraint("exchange IN ('NASDAQ','NYSE')"),
        sa.CheckConstraint("status IN ('verified','discovery_only')"),
        sa.ForeignKeyConstraint(
            ["issuer"],
            ["discovery_companies.id"],
        ),
        sa.ForeignKeyConstraint(
            ["roster"],
            ["discovery_rosters.id"],
        ),
        sa.PrimaryKeyConstraint("roster", "issuer"),
        sa.UniqueConstraint("roster", "ticker"),
    )
    op.create_table(
        "discovery_source_policies",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("roster", sa.Text(), nullable=False),
        sa.Column("issuer", sa.Text(), nullable=True),
        sa.Column("publisher", sa.Text(), nullable=False),
        sa.Column("host", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=False),
        sa.Column("uses", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("quote_limit", sa.Integer(), nullable=False),
        sa.Column("rights_ref", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.CheckConstraint("valid_from < expires AND quote_limit BETWEEN 0 AND 2000"),
        sa.ForeignKeyConstraint(
            ["issuer"],
            ["discovery_companies.id"],
        ),
        sa.ForeignKeyConstraint(
            ["roster"],
            ["discovery_rosters.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "roster"),
    )
    op.create_table(
        "discovery_theme_companies",
        sa.Column("theme_id", sa.Text(), nullable=False),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("field", sa.Text(), nullable=False),
        sa.Column("disclosed", sa.Boolean(), nullable=False),
        sa.Column("risk", sa.Text(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["discovery_event_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["issuer"],
            ["discovery_companies.id"],
        ),
        sa.ForeignKeyConstraint(
            ["theme_id"],
            ["discovery_theme_revisions.id"],
        ),
        sa.PrimaryKeyConstraint("theme_id", "issuer", "role", "event_id"),
    )
    op.create_table(
        "discovery_theme_events",
        sa.Column("theme_id", sa.Text(), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("field", sa.Text(), nullable=False),
        sa.Column("stance", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["discovery_event_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["theme_id"],
            ["discovery_theme_revisions.id"],
        ),
        sa.PrimaryKeyConstraint("theme_id", "event_id", "field", "stance"),
    )
    op.create_index(
        "ix_discovery_support_event", "discovery_theme_events", ["event_id"], unique=False
    )
    op.create_table(
        "discovery_article_revisions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("policy", sa.Text(), nullable=False),
        sa.Column("provider_key", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("precision", sa.Text(), nullable=False),
        sa.Column("imported", sa.Boolean(), nullable=False),
        sa.Column("legacy_id", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.ForeignKeyConstraint(
            ["policy"],
            ["discovery_source_policies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("policy", "provider_key", "revision"),
    )
    op.create_table(
        "discovery_checkpoints",
        sa.Column("policy", sa.Text(), nullable=False),
        sa.Column("job", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("cursor", sa.Text(), nullable=False),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.ForeignKeyConstraint(
            ["policy"],
            ["discovery_source_policies.id"],
        ),
        sa.PrimaryKeyConstraint("policy", "job"),
    )
    op.create_table(
        "discovery_coverage_intervals",
        sa.Column("policy", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.CheckConstraint("start_at < end_at"),
        sa.ForeignKeyConstraint(
            ["generation"],
            ["discovery_generations.id"],
        ),
        sa.ForeignKeyConstraint(
            ["policy"],
            ["discovery_source_policies.id"],
        ),
        sa.PrimaryKeyConstraint("policy", "generation"),
    )
    op.create_table(
        "discovery_passages",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("article_id", sa.Text(), nullable=False),
        sa.Column("field", sa.Text(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(1536), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("start_offset >= 0 AND end_offset > start_offset"),
        sa.ForeignKeyConstraint(
            ["article_id"],
            ["discovery_article_revisions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_discovery_passage_article", "discovery_passages", ["article_id"], unique=False
    )
    op.create_index(
        "ix_discovery_passage_cosine",
        "discovery_passages",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_table(
        "discovery_event_evidence",
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("field", sa.Text(), nullable=False),
        sa.Column("passage", sa.Text(), nullable=False),
        sa.Column("stance", sa.Text(), nullable=False),
        sa.Column("extractor", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["discovery_event_revisions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["passage"],
            ["discovery_passages.id"],
        ),
        sa.PrimaryKeyConstraint("event_id", "field", "passage", "stance"),
    )
    op.create_index(
        "ix_discovery_evidence_passage", "discovery_event_evidence", ["passage"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_discovery_evidence_passage", table_name="discovery_event_evidence")
    op.drop_table("discovery_event_evidence")
    op.drop_index(
        "ix_discovery_passage_cosine",
        table_name="discovery_passages",
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.drop_index("ix_discovery_passage_article", table_name="discovery_passages")
    op.drop_table("discovery_passages")
    op.drop_table("discovery_coverage_intervals")
    op.drop_table("discovery_checkpoints")
    op.drop_table("discovery_article_revisions")
    op.drop_index("ix_discovery_support_event", table_name="discovery_theme_events")
    op.drop_table("discovery_theme_events")
    op.drop_table("discovery_theme_companies")
    op.drop_table("discovery_source_policies")
    op.drop_table("discovery_roster_members")
    op.drop_table("discovery_event_companies")
    op.drop_index("ix_discovery_theme_generation", table_name="discovery_theme_revisions")
    op.drop_table("discovery_theme_revisions")
    op.drop_table("discovery_rosters")
    op.drop_table("discovery_owner_actions")
    op.drop_table("discovery_notices")
    op.drop_index("ix_discovery_event_generation", table_name="discovery_event_revisions")
    op.drop_index("ix_discovery_event_commitment", table_name="discovery_event_revisions")
    op.drop_table("discovery_event_revisions")
    op.drop_table("discovery_decisions")
    op.drop_table("discovery_reservations")
    op.drop_index("ix_discovery_known", table_name="discovery_generations")
    op.drop_table("discovery_generations")
    op.drop_table("discovery_companies")
