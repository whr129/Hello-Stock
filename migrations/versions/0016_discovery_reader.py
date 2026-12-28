"""Read-only, permission-filtered discovery boundaries. No grants or clients enabled."""

from alembic import op

revision = "0016_discovery_reader"
down_revision = "0015_discovery_previews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE VIEW discovery_read_boundary WITH (security_barrier=true) AS
        SELECT coalesce(max(id),0) AS generation FROM discovery_generations
    """)
    op.execute("""
        CREATE VIEW discovery_read_coverage WITH (security_barrier=true) AS
        SELECT r.generation AS roster_generation, r.id AS roster, r.effective,
               g.known_at AS registered_at,
               m.issuer,m.status,m.industry,m.ticker,m.aliases,
               (s.enabled AND s.valid_from<=CURRENT_TIMESTAMP AND s.expires>CURRENT_TIMESTAMP
                AND s.quote_limit>0 AND s.uses ?& ARRAY['fetch','store','index','quote'])
                AS permitted,
               i.generation,i.start_at,i.end_at,i.complete
        FROM discovery_rosters r
        JOIN discovery_generations g ON g.id=r.generation
        JOIN discovery_roster_members m ON m.roster=r.id
        LEFT JOIN discovery_source_policies s ON s.issuer=m.issuer AND s.roster=m.roster
        LEFT JOIN discovery_coverage_intervals i ON i.policy=s.id
    """)
    op.execute("""
        CREATE VIEW discovery_read_facts WITH (security_barrier=true) AS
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
    """)
    op.execute("""
        CREATE VIEW discovery_read_support WITH (security_barrier=true) AS
        SELECT t.id,t.mechanism,t.revision,t.status,t.generation,g.known_at,
               l.event_id, x.issuer,x.role,x.disclosed,x.risk,x.question,
               EXISTS (SELECT 1 FROM discovery_theme_revisions newer
                       WHERE newer.mechanism=t.mechanism AND newer.revision>t.revision
                         AND newer.status='suspended') AS locked
        FROM discovery_theme_revisions t
        JOIN discovery_generations g ON g.id=t.generation
        JOIN discovery_theme_events l ON l.theme_id=t.id
        LEFT JOIN discovery_theme_companies x ON x.theme_id=t.id AND x.event_id=l.event_id
        WHERE t.status IN ('approved','suspended') AND NOT EXISTS (
            SELECT 1 FROM discovery_theme_events a
            WHERE a.theme_id=t.id AND NOT EXISTS (
                SELECT 1 FROM discovery_read_facts f
                WHERE f.event_id=a.event_id AND f.stance != 'reprint'
            )
        )
    """)


def downgrade() -> None:
    for view in ("support", "facts", "coverage", "boundary"):
        op.execute(f"DROP VIEW discovery_read_{view}")
