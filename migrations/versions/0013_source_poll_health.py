"""Keep bounded collection incidents separate from user-editable source config."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0013_source_poll_health"
down_revision = "0012_poll_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sources", sa.Column("poll_health", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("sources", "poll_health")
