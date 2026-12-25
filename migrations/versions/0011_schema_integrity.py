"""Enforce required timestamps and embedding owners while preserving historical data.

Run this file directly for the same read-only checks before draining writers.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "0011_schema_integrity"
down_revision = "0010_source_articles"
branch_labels = None
depends_on = None

# Frozen here so future model changes cannot alter the migration or its downgrade.
REQUIRED = {
    "article_embeddings": ("article_id", "created_at"),
    "articles": ("created_at",),
    "feedback": ("created_at",),
    "job_runs": ("started_at",),
    "long_term_memories": ("created_at", "updated_at"),
    "market_snapshots": ("captured_at",),
    "memory_embeddings": ("memory_id", "created_at"),
    "quality_events": ("created_at",),
    "short_term_sessions": ("updated_at",),
    "sources": ("created_at",),
    "summaries": ("created_at",),
    "summary_embeddings": ("summary_id", "created_at"),
    "users": ("created_at", "updated_at"),
}
MEMORY_INDEX = "ix_long_term_memories_public_id"


def preflight(connection: sa.Connection) -> None:
    """One scan per table. Report only counts, never row contents or identifiers."""
    missing = []
    for table, columns in REQUIRED.items():
        counts = ", ".join(f"count(*) FILTER (WHERE {name} IS NULL)" for name in columns)
        row = connection.exec_driver_sql(f"SELECT {counts} FROM {table}").one()
        for column, count in zip(columns, row, strict=True):
            if count:
                missing.append(f"{table}.{column}={count}")
    if missing:
        raise RuntimeError(
            "Missing required values. Recover from verified records before retrying. "
            + ", ".join(missing)
        )
    inspector = sa.inspect(connection)
    constraints = inspector.get_unique_constraints("long_term_memories")
    indexes = inspector.get_indexes("long_term_memories")
    if not any(c["column_names"] == ["public_id"] for c in constraints) or not any(
        i["name"] == MEMORY_INDEX
        and i["unique"]
        and i["column_names"] == ["public_id"]
        and not i.get("duplicates_constraint")
        for i in indexes
    ):
        raise RuntimeError(
            "Unexpected memory public ID uniqueness objects. Inspect before upgrade."
        )


def _nullability(action: str) -> None:
    for table, columns in REQUIRED.items():
        # PostgreSQL can validate multiple columns in one table scan.
        changes = ", ".join(f"ALTER COLUMN {column} {action} NOT NULL" for column in columns)
        op.execute(f"ALTER TABLE {table} {changes}")


def upgrade() -> None:
    if context.is_offline_mode():
        # SET NOT NULL validates existing rows even in generated SQL. Also verify
        # the surviving unique constraint before dropping the standalone index.
        op.execute("""
            DO $$ BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint c
                    JOIN pg_attribute a ON a.attrelid = c.conrelid
                    WHERE c.conrelid = 'long_term_memories'::regclass
                      AND c.contype = 'u' AND c.conkey = ARRAY[a.attnum]
                      AND a.attname = 'public_id'
                ) THEN
                    RAISE EXCEPTION 'Missing memory public ID uniqueness constraint';
                END IF;
            END $$;
        """)
    else:
        preflight(op.get_bind())
    _nullability("SET")
    # 0001 also created a unique constraint with its own index. Keep that constraint.
    op.drop_index(MEMORY_INDEX, table_name="long_term_memories")


def downgrade() -> None:
    op.create_index(MEMORY_INDEX, "long_term_memories", ["public_id"], unique=True)
    _nullability("DROP")


if __name__ == "__main__":
    from news_agent.settings import get_settings

    with sa.create_engine(get_settings().sync_database_url).begin() as connection:
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        preflight(connection)
    print("Schema 0011 preflight passed")
