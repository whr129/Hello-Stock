"""Keep independently certified coverage behind its observation time."""

from alembic import op

revision = "0021_inventory_coverage"
down_revision = "0020_theme_writer"
branch_labels = None
depends_on = None


_VIEW = """CREATE OR REPLACE VIEW discovery_read_coverage WITH (security_barrier=true) AS
        SELECT r.generation AS roster_generation, r.id AS roster, r.effective,
               g.known_at AS registered_at,
               m.issuer,m.status,m.industry,m.ticker,m.aliases,
               (s.enabled AND s.valid_from<=CURRENT_TIMESTAMP AND s.expires>CURRENT_TIMESTAMP
                AND s.quote_limit>0 AND s.uses ?& ARRAY['fetch','store','index','quote']{bound})
                AS permitted,
               i.generation,i.start_at,i.end_at,i.complete,
               s.id AS policy,s.valid_from AS source_start{extra}
        FROM discovery_rosters r
        JOIN discovery_generations g ON g.id=r.generation
        JOIN discovery_roster_members m ON m.roster=r.id
        LEFT JOIN discovery_source_policies s ON s.issuer=m.issuer AND s.roster=m.roster
        LEFT JOIN discovery_coverage_intervals i ON i.policy=s.id
        LEFT JOIN discovery_generations observed ON observed.id=i.generation
"""

_BOUND = """
                AND NOT EXISTS (
                    SELECT 1 FROM discovery_capture_sources b
                    WHERE b.policy=s.id AND NOT EXISTS (
                        SELECT 1 FROM sources feed WHERE feed.id=b.source_id
                        AND feed.enabled AND feed.owner_user_id IS NULL
                        AND feed.provider='issuer_rss' AND feed.url=s.source
                        AND feed.external_account=feed.url
                        AND (NOT (feed.config ? 'feed_url')
                             OR feed.config->>'feed_url'=feed.url)
                        AND feed.config->>'issuer_id'=s.issuer
                        AND feed.config->>'issuer_ticker'=m.ticker
                        AND feed.config @> '{"pipeline_tier":"v2_issuer",
                            "research_review_kind":"issuer_release",
                            "research_enabled": true,"alert_enabled": false}'
                    )
                )"""


def upgrade() -> None:
    # Append the column to preserve reader grants and the existing security barrier.
    op.execute(_VIEW.format(extra=", observed.known_at AS covered_known_at", bound=_BOUND))


def downgrade() -> None:
    # PostgreSQL cannot remove a view column in place. Operators must reapply reader grants.
    op.execute("DROP VIEW discovery_read_coverage")
    op.execute(_VIEW.format(extra="", bound=""))
