"""Preserve Census indicators that share a landing page."""

import sqlalchemy as sa
from alembic import op

revision = "0024_census_indicators"
down_revision = "0023_company_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("articles", sa.Column("feed_item_id", sa.String(64), nullable=True))
    # Preserve the last attributable projection. Earlier overwritten values cannot be inferred.
    op.execute("""
        WITH census AS (
            SELECT a.id, CASE WHEN a.url LIKE 'https://www.census.gov/%'
                AND jsonb_typeof(a.provider_metadata->'provider_key') = 'string'
                AND a.provider_metadata->>'provider_key' ~ '^[a-z][a-z0-9_]{0,63}$'
                THEN a.provider_metadata->>'provider_key' END AS indicator
            FROM articles a JOIN sources s ON a.source_id = s.id
            WHERE s.owner_user_id IS NULL AND s.provider = 'rss'
              AND s.url = 'https://www.census.gov/economic-indicators/indicator.xml'
              AND COALESCE(NULLIF(s.config->>'feed_url', ''), NULLIF(s.external_account, ''),
                           s.url) = s.url
        )
        UPDATE articles a SET feed_item_id = c.indicator,
            source_verified = a.source_verified AND c.indicator IS NOT NULL
        FROM census c WHERE a.id = c.id
    """)
    op.create_unique_constraint(
        "uq_articles_url_source_item", "articles", ["url", "source_id", "feed_item_id"],
        postgresql_nulls_not_distinct=True,
    )
    op.drop_constraint("uq_articles_url_source", "articles", type_="unique")


def downgrade() -> None:
    # Refuse to collapse separate articles or orphan their citations.
    op.create_unique_constraint(
        "uq_articles_url_source", "articles", ["url", "source_id"],
        postgresql_nulls_not_distinct=True,
    )
    op.drop_constraint("uq_articles_url_source_item", "articles", type_="unique")
    op.drop_column("articles", "feed_item_id")
