"""Fence legacy and discovery theme writers with a transaction-scoped epoch."""

import sqlalchemy as sa
from alembic import op

revision = "0020_theme_writer"
down_revision = "0019_discovery_capture"
branch_labels = None
depends_on = None

_TABLES = (
    "themes",
    "theme_companies",
    "theme_events",
    "discovery_theme_revisions",
    "discovery_theme_events",
    "discovery_theme_companies",
)


def upgrade() -> None:
    op.create_table(
        "discovery_theme_writer",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("owner", sa.Text, nullable=False, server_default="legacy"),
        sa.Column("epoch", sa.BigInteger, nullable=False, server_default="0"),
        sa.CheckConstraint("id = 1"),
        sa.CheckConstraint("owner IN ('legacy', 'discovery', 'paused')"),
        sa.CheckConstraint("epoch >= 0"),
    )
    op.execute("INSERT INTO discovery_theme_writer (id) VALUES (1)")
    op.execute("REVOKE ALL ON discovery_theme_writer FROM PUBLIC")
    op.execute("""
        CREATE FUNCTION public.switch_theme_writer(expected bigint, target text)
        RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        DECLARE next_epoch bigint;
        BEGIN
            IF target NOT IN ('legacy', 'discovery', 'paused') OR target IS NULL THEN
                RAISE EXCEPTION 'Invalid theme writer target';
            END IF;
            UPDATE public.discovery_theme_writer SET owner = target, epoch = epoch + 1
                WHERE id = 1 AND epoch = expected RETURNING epoch INTO next_epoch;
            IF next_epoch IS NULL THEN
                RAISE EXCEPTION 'Stale or missing theme writer epoch';
            END IF;
            RETURN next_epoch;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.switch_theme_writer(bigint, text) FROM PUBLIC")
    op.execute("""
        CREATE FUNCTION public.lock_legacy_capture() RETURNS boolean
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
            SELECT owner = 'legacy' FROM public.discovery_theme_writer WHERE id = 1 FOR SHARE
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.lock_legacy_capture() FROM PUBLIC")
    op.execute("""
        CREATE FUNCTION public.acquire_discovery_theme_lease(
            expected bigint, discovery_mode text, legacy_mode text)
        RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, public AS $$
        DECLARE active_owner text; active_epoch bigint;
        BEGIN
            IF discovery_mode IS NULL OR discovery_mode NOT IN ('shadow', 'private')
                OR legacy_mode IS DISTINCT FROM 'off' THEN
                RAISE EXCEPTION 'Incompatible theme discovery modes';
            END IF;
            SELECT owner, epoch INTO active_owner, active_epoch
                FROM public.discovery_theme_writer WHERE id = 1 FOR SHARE;
            IF active_owner IS DISTINCT FROM 'discovery'
                OR active_epoch IS DISTINCT FROM expected OR expected IS NULL THEN
                RAISE EXCEPTION 'Stale or inactive discovery writer';
            END IF;
            PERFORM set_config('hello_stock.theme_writer_epoch', active_epoch::text, true);
            RETURN active_epoch;
        END $$
    """)
    op.execute("""
        REVOKE ALL ON FUNCTION public.acquire_discovery_theme_lease(bigint, text, text)
        FROM PUBLIC
    """)
    op.execute("""
        CREATE FUNCTION public.guard_theme_writer() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
        DECLARE active_owner text; active_epoch bigint;
        BEGIN
            SELECT owner, epoch INTO active_owner, active_epoch
                FROM public.discovery_theme_writer WHERE id = 1 FOR SHARE;
            IF TG_TABLE_NAME IN (
                'discovery_theme_revisions', 'discovery_theme_events', 'discovery_theme_companies'
            ) THEN
                IF active_owner IS DISTINCT FROM 'discovery'
                    OR current_setting('hello_stock.theme_writer_epoch', true)
                        IS DISTINCT FROM active_epoch::text THEN
                    RAISE EXCEPTION 'Discovery theme writer is fenced';
                END IF;
            ELSIF active_owner IS DISTINCT FROM 'legacy' THEN
                RAISE EXCEPTION 'Legacy theme writer is fenced';
            END IF;
            RETURN NULL;
        END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.guard_theme_writer() FROM PUBLIC")
    for table in _TABLES:
        op.execute(f"""
            CREATE TRIGGER guard_theme_writer
            BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION public.guard_theme_writer()
        """)


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP TRIGGER IF EXISTS guard_theme_writer ON {table}")
    op.execute("DROP FUNCTION public.guard_theme_writer()")
    op.execute("DROP FUNCTION IF EXISTS public.lock_legacy_capture()")
    op.execute("DROP FUNCTION public.acquire_discovery_theme_lease(bigint, text, text)")
    op.execute("DROP FUNCTION public.switch_theme_writer(bigint, text)")
    op.drop_table("discovery_theme_writer")
