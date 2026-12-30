"""Move the configured list out of poll state, retaining existing headline references."""

import json
from importlib.resources import files

import sqlalchemy as sa
from alembic import op

revision = "0023_company_registry"
down_revision = "0022_retire_focused_roster"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
