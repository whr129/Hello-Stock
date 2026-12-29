"""Bind reviewed issuer sources and commit observation receipts with capture."""

import sqlalchemy as sa
from alembic import op

revision = "0019_discovery_capture"
down_revision = "0018_discovery_coverage"
branch_labels = None
depends_on = None


# Preserve grants and the security barrier. Readers never need base-table privileges.
_FACTS = """
        CREATE OR REPLACE VIEW discovery_read_facts WITH (security_barrier=true) AS
        SELECT e.event, e.id AS event_id, e.revision, e.previous, e.action,
               e.product,e.period,e.validity,e.reason,e.generation,g.known_at,
               e.attributes, m.aliases,
               EXISTS (SELECT 1 FROM discovery_event_revisions newer
                       WHERE newer.event=e.event AND newer.revision>e.revision)
                       AS superseded,
               a.generation AS citation_generation, a.published_at,a.observed_at,
               a.precision,a.url,p.publisher,p.issuer,m.ticker,m.role,m.industry,
               x.id AS ref,x.excerpt,l.stance, p.uses ? 'export' AS exportable
        FROM discovery_event_revisions e
        JOIN discovery_generations g ON g.id=e.generation
        JOIN discovery_event_evidence l ON l.event_id=e.id AND l.field='action'
        JOIN discovery_passages x ON x.id=l.passage
        JOIN discovery_article_revisions a ON a.id=x.article_id
        JOIN discovery_source_policies p ON p.id=a.policy
        LEFT JOIN discovery_roster_members m ON m.roster=p.roster AND m.issuer=p.issuer
        WHERE NOT a.imported AND p.enabled AND p.valid_from <= CURRENT_TIMESTAMP
          AND p.expires > CURRENT_TIMESTAMP AND p.uses ?& ARRAY['index','quote','store']
          AND length(x.excerpt) BETWEEN 1 AND least(2000,p.quote_limit)
          AND (p.issuer IS NULL OR m.status='verified')
"""
_PENDING = """
          AND NOT EXISTS (
              SELECT 1 FROM discovery_capture_sources b
              WHERE b.policy = p.id AND NOT EXISTS (
                  SELECT 1 FROM sources s
                  JOIN market_observations o ON o.source_id=s.id AND o.id=a.legacy_id
                  WHERE s.id=b.source_id AND s.enabled AND s.owner_user_id IS NULL
                    AND s.provider='issuer_rss' AND s.url=p.source AND s.external_account=s.url
                    AND (NOT (s.config ? 'feed_url') OR s.config->>'feed_url'=s.url)
                    AND s.config->>'issuer_id'=p.issuer AND s.config->>'issuer_ticker'=m.ticker
                    AND s.config @> '{"pipeline_tier":"v2_issuer",
                                     "research_review_kind":"issuer_release",
                                     "research_enabled": true,"alert_enabled": false}'
                    AND o.public AND o.source_identity='source:' || s.id::text
                    AND o.provider_key=a.provider_key AND o.url=a.url
                    AND NOT EXISTS (
                        SELECT 1 FROM market_observations newer
                        WHERE newer.source_identity=o.source_identity
                          AND newer.provider_key=o.provider_key AND newer.revision>o.revision
                          AND NOT EXISTS (
                              SELECT 1 FROM discovery_capture_receipts r
                              WHERE r.policy=p.id AND r.observation=newer.id
                                AND r.status IN ('admitted','duplicate','reprint')
                          )
                    )
              )
          )
"""


def upgrade() -> None:
    op.create_table(
        "discovery_capture_sources",
        sa.Column(
            "policy", sa.Text, sa.ForeignKey("discovery_source_policies.id"), primary_key=True
        ),
        sa.Column("source_id", sa.Integer, nullable=False),
        sa.Column("product", sa.Text, nullable=False),
    )
    op.create_table(
        "discovery_capture_receipts",
        sa.Column(
            "policy", sa.Text, sa.ForeignKey("discovery_source_policies.id"), primary_key=True
        ),
        sa.Column("observation", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column(
            "generation", sa.BigInteger, sa.ForeignKey("discovery_generations.id"), nullable=False
        ),
        sa.Column("status", sa.Text, nullable=False),
    )
    op.execute(_FACTS + _PENDING)


def downgrade() -> None:
    op.execute(_FACTS)
    op.drop_table("discovery_capture_receipts")
    op.drop_table("discovery_capture_sources")
