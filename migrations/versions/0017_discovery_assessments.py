"""Separate dated, revision-specific materiality from theme votes."""

import sqlalchemy as sa
from alembic import op

revision = "0017_discovery_assessments"
down_revision = "0016_discovery_reader"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "discovery_assessments",
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("policy", sa.Text(), nullable=False),
        sa.Column("materiality", sa.Numeric(10, 8), nullable=False),
        sa.CheckConstraint("materiality BETWEEN 0 AND 3"),
        sa.ForeignKeyConstraint(["event_id"], ["discovery_event_revisions.id"]),
        sa.ForeignKeyConstraint(["generation"], ["discovery_generations.id"]),
        sa.PrimaryKeyConstraint("event_id", "generation"),
    )
    op.execute("""
        CREATE VIEW discovery_read_assessments WITH (security_barrier=true) AS
        SELECT a.event_id, a.generation, g.known_at, a.policy, a.materiality
        FROM discovery_assessments a JOIN discovery_generations g ON g.id=a.generation
        WHERE EXISTS (SELECT 1 FROM discovery_read_facts f
                      WHERE f.event_id=a.event_id AND f.stance='support')
    """)


def downgrade() -> None:
    op.execute("DROP VIEW discovery_read_assessments")
    op.drop_table("discovery_assessments")
