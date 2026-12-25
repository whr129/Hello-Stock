"""Index chronological runtime reads and retain hourly poll counters."""

import sqlalchemy as sa
from alembic import op

revision = "0012_poll_retention"
down_revision = "0011_schema_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_runtime_runs_started_at_brin",
        "runtime_runs",
        ["started_at"],
        postgresql_using="brin",
    )
    op.create_table(
        "runtime_poll_hours",
        sa.Column("hour", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("workflow", sa.String(64), primary_key=True),
        sa.Column("run_count", sa.BigInteger(), nullable=False),
        sa.Column("evidence_count", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("runtime_poll_hours")
    op.drop_index("ix_runtime_runs_started_at_brin", table_name="runtime_runs")
