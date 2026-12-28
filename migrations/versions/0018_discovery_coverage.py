"""Expose policy boundaries for per-source coverage without exposing publisher details."""

from alembic import op

revision = "0018_discovery_coverage"
down_revision = "0017_discovery_assessments"
branch_labels = None
depends_on = None


# Preserve the security barrier and all existing columns, types, ordering and grants on upgrade.
_VIEW = """CREATE OR REPLACE VIEW discovery_read_coverage WITH (security_barrier=true) AS
        SELECT r.generation AS roster_generation, r.id AS roster, r.effective,
               g.known_at AS registered_at,
               m.issuer,m.status,m.industry,m.ticker,m.aliases,
               (s.enabled AND s.valid_from<=CURRENT_TIMESTAMP AND s.expires>CURRENT_TIMESTAMP
                AND s.quote_limit>0 AND s.uses ?& ARRAY['fetch','store','index','quote'])
                AS permitted,
               i.generation,i.start_at,i.end_at,i.complete{extra}
        FROM discovery_rosters r
        JOIN discovery_generations g ON g.id=r.generation
        JOIN discovery_roster_members m ON m.roster=r.id
        LEFT JOIN discovery_source_policies s ON s.issuer=m.issuer AND s.roster=m.roster
        LEFT JOIN discovery_coverage_intervals i ON i.policy=s.id
"""


def upgrade() -> None:
    op.execute(_VIEW.format(extra=", s.id AS policy, s.valid_from AS source_start"))


def downgrade() -> None:
    # PostgreSQL cannot remove columns with CREATE OR REPLACE VIEW. As for 0016,
    # leave any reader grants to the operator after an isolated downgrade.
    op.execute("DROP VIEW discovery_read_coverage")
    op.execute(_VIEW.format(extra=""))
