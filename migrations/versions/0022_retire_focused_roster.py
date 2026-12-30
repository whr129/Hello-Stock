"""Close the active focused V2 roster without deleting its historical membership."""

from alembic import op

revision = "0022_retire_focused_roster"
down_revision = "0021_inventory_coverage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE universe_versions ADD COLUMN retired_at TIMESTAMPTZ")
    # The old importer required an explicit focused selection for fewer than 500.
    op.execute("""
        UPDATE universe_versions AS v SET active = false, retired_at = CURRENT_TIMESTAMP
        WHERE v.active AND (
            SELECT count(*) FROM universe_members m WHERE m.list_version = v.list_version
        ) BETWEEN 1 AND 499
    """)


def downgrade() -> None:
    # Never replace a newer roster on rollback.
    op.execute("""
        UPDATE universe_versions SET active = true
        WHERE retired_at IS NOT NULL AND NOT EXISTS (
            SELECT FROM universe_versions WHERE active
        )
    """)
    op.execute("ALTER TABLE universe_versions DROP COLUMN retired_at")
