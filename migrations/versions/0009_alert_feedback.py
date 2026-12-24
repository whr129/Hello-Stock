"""Add private one-response-per-user alert feedback.

Revision ID: 0009_alert_feedback
Revises: 0008_versioned_research
"""

import sqlalchemy as sa
from alembic import op

revision = "0009_alert_feedback"
down_revision = "0008_versioned_research"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alert_feedback",
        sa.Column("delivery_id", sa.Integer(), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=False),
        sa.Column("rating", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("delivery_id", "telegram_user_id"),
        sa.ForeignKeyConstraint(
            ["delivery_id"], ["market_alert_deliveries.id"], ondelete="CASCADE"
        ),
        sa.CheckConstraint("rating IN ('useful', 'already_knew', 'irrelevant')"),
        sa.CheckConstraint("chat_id = telegram_user_id AND chat_id > 0"),
    )


def downgrade() -> None:
    op.drop_table("alert_feedback")
