"""Keep private discovery preview intents and simulated receipts outside reader grants."""

import sqlalchemy as sa
from alembic import op

revision = "0015_discovery_previews"
down_revision = "0014_discovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "discovery_preview_owners",
        sa.Column("owner", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("epoch", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.JSON(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("owner > 0 AND epoch >= 0"),
    )
    op.create_table(
        "discovery_outbox",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "owner",
            sa.BigInteger(),
            sa.ForeignKey("discovery_preview_owners.owner"),
            nullable=False,
        ),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("due", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempt", sa.Text()),
        sa.Column("epoch", sa.Integer(), nullable=False),
        sa.CheckConstraint("channel IN ('approval', 'daily', 'weekly')"),
        sa.CheckConstraint("status IN ('queued', 'unknown', 'confirmed', 'cancelled')"),
        sa.UniqueConstraint("owner", "channel", "period"),
    )
    op.create_index(
        "ix_discovery_preview_due", "discovery_outbox", ["owner", "status", "priority", "due"]
    )
    op.create_table(
        "discovery_receipts",
        sa.Column("id", sa.Text(), sa.ForeignKey("discovery_outbox.id"), primary_key=True),
        sa.Column("owner", sa.BigInteger(), nullable=False),
        sa.Column("message", sa.BigInteger(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner", "message"),
    )
    op.create_table(
        "discovery_review_periods",
        sa.Column("owner", sa.BigInteger(), primary_key=True),
        sa.Column("period", sa.Text(), primary_key=True),
        sa.Column("id", sa.Text(), sa.ForeignKey("discovery_outbox.id"), nullable=False),
    )
    op.create_table(
        "discovery_ratings",
        sa.Column("id", sa.Text(), sa.ForeignKey("discovery_receipts.id"), primary_key=True),
        sa.Column("item", sa.Text(), primary_key=True),
        sa.Column("kind", sa.Text(), primary_key=True),
        sa.Column("label", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("discovery_ratings")
    op.drop_table("discovery_review_periods")
    op.drop_table("discovery_receipts")
    op.drop_table("discovery_outbox")
    op.drop_table("discovery_preview_owners")
