"""Keep article revisions and trust within each source.

Revision ID: 0010_source_articles
Revises: 0009_alert_feedback
"""

import sqlalchemy as sa
from alembic import op

revision = "0010_source_articles"
down_revision = "0009_alert_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A legacy row can contain data from several feeds. Keep it for history,
    # but require a fresh observation from its source before trusting it.
    op.add_column(
        "articles",
        sa.Column("source_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_unique_constraint(
        "uq_articles_url_source", "articles", ["url", "source_id"],
        postgresql_nulls_not_distinct=True,
    )
    op.drop_constraint("articles_url_key", "articles", type_="unique")


def downgrade() -> None:
    # Refuse the downgrade atomically once URLs have multiple sources. Never
    # collapse, rewrite or delete the corresponding articles or their references.
    op.create_unique_constraint("articles_url_key", "articles", ["url"])
    op.drop_constraint("uq_articles_url_source", "articles", type_="unique")
    op.drop_column("articles", "source_verified")
