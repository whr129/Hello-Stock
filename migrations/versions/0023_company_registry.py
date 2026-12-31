"""Move the configured list out of poll state, retaining existing headline references."""

import json
from importlib.resources import files

import sqlalchemy as sa
from alembic import op

revision = "0023_company_registry"
down_revision = "0022_retire_focused_roster"
branch_labels = None
depends_on = None


def preflight(connection: sa.Connection) -> None:
    from news_agent.v2.registry import Registry

    cursor = connection.scalar(
        sa.text("SELECT cursor FROM source_cursors WHERE source_identity='gdelt:discovery'")
    )
    if cursor is None:
        return
    try:
        registry = Registry(members=cursor.get("members"))
    except ValueError:
        raise ValueError(
            "Check the existing company list for invalid or ambiguous names and symbols"
        ) from None
    if registry.manifest()["scope_id"] != cursor.get("scope_id"):
        raise ValueError("Existing company list does not match the headline fingerprint")


def upgrade() -> None:
    if not op.get_context().as_sql:
        preflight(op.get_bind())
    op.execute("""
        CREATE TABLE company_registry (
            id SERIAL PRIMARY KEY,
            registered_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            members JSONB NOT NULL
        )
    """)
    # Preserve the operator's list and its fingerprint. Only add editorial metadata
    # when both the issuer and symbol match the bundled company.
    seed = files("news_agent.v2").joinpath("companies.json").read_text(encoding="utf-8")
    hints = {
        c["issuer_id"]: {k: c[k] for k in ("ticker", "industry", "keywords")}
        for c in json.loads(seed)["members"]
    }
    op.execute(
        sa.text("""
        INSERT INTO company_registry (members)
        SELECT jsonb_agg(
            CASE WHEN hint->>'ticker' = member->>'ticker' THEN hint || member ELSE member END
            ORDER BY member->>'issuer_id'
        )
        FROM source_cursors c
        CROSS JOIN LATERAL jsonb_array_elements(c.cursor->'members') member
        CROSS JOIN LATERAL (SELECT CAST(:hints AS jsonb) -> (member->>'issuer_id') AS hint) h
        WHERE c.source_identity = 'gdelt:discovery'
        HAVING count(*) > 0
    """).bindparams(hints=json.dumps(hints))
    )
    op.execute("""
        UPDATE source_cursors SET cursor = cursor - 'members'
        WHERE source_identity = 'gdelt:discovery' AND EXISTS (SELECT FROM company_registry)
    """)


def downgrade() -> None:
    op.execute("""
        WITH latest AS (SELECT members FROM company_registry ORDER BY id DESC LIMIT 1)
        UPDATE source_cursors SET cursor = cursor || jsonb_build_object('members', (
            SELECT jsonb_agg(member - 'industry' - 'keywords' ORDER BY member->>'issuer_id')
            FROM jsonb_array_elements(latest.members) member
        )) FROM latest WHERE source_identity = 'gdelt:discovery'
    """)
    op.drop_table("company_registry")


if __name__ == "__main__":
    from news_agent.settings import get_settings

    with sa.create_engine(get_settings().sync_database_url).begin() as connection:
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        preflight(connection)
    print("Company registry preflight passed")
