"""Track private, bounded article readings separately from verified event evidence."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0025_article_readings"
down_revision = "0024_census_indicators"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_readings",
        sa.Column(
            "observation_id", sa.Integer(),
            sa.ForeignKey("market_observations.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(48), nullable=False),
        sa.Column("receipt", JSONB, nullable=False),
    )
    op.create_index("ix_article_readings_expires_at", "article_readings", ["expires_at"])


def downgrade() -> None:
    op.drop_table("article_readings")
