"""Add versioned issuer, evidence, theme and completed-run storage.

Revision ID: 0008_versioned_research
Revises: 0007_market_alerts
"""

from alembic import op

revision = "0008_versioned_research"
down_revision = "0007_market_alerts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
CREATE TABLE event_revisions (
    id SERIAL NOT NULL,
    event_key VARCHAR(255) NOT NULL,
    revision INTEGER NOT NULL,
    event_type VARCHAR(64) NOT NULL,
    known_at TIMESTAMP WITH TIME ZONE NOT NULL,
    status VARCHAR(32) NOT NULL,
    prior_revision_id INTEGER,
    payload JSONB NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (event_key, revision),
    CHECK (revision > 0),
    FOREIGN KEY(prior_revision_id) REFERENCES event_revisions (id)
)
    """)
    op.execute("CREATE INDEX ix_events_known ON event_revisions (known_at)")
    op.execute("""
CREATE TABLE research_budgets (
    period VARCHAR(7) NOT NULL,
    purpose VARCHAR(32) NOT NULL,
    spent_usd NUMERIC(18, 8) NOT NULL,
    reserved_usd NUMERIC(18, 8) NOT NULL,
    PRIMARY KEY (period, purpose),
    CHECK (spent_usd >= 0 AND reserved_usd >= 0)
)
    """)
    op.execute("""
CREATE TABLE source_cursors (
    source_identity VARCHAR(255) NOT NULL,
    cursor JSONB NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    PRIMARY KEY (source_identity)
)
    """)
    op.execute("""
CREATE TABLE themes (
    id VARCHAR(128) NOT NULL,
    version INTEGER NOT NULL,
    name VARCHAR(128) NOT NULL,
    definition TEXT NOT NULL,
    parent_id VARCHAR(128),
    status VARCHAR(32) NOT NULL,
    aliases JSONB NOT NULL,
    embedding VECTOR(1536),
    embedding_model VARCHAR(128),
    known_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id, version)
)
    """)
    op.execute("""
CREATE TABLE universe_versions (
    list_version VARCHAR(128) NOT NULL,
    effective_at TIMESTAMP WITH TIME ZONE NOT NULL,
    imported_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    source TEXT NOT NULL,
    currency VARCHAR(3) NOT NULL,
    fingerprint VARCHAR(64) NOT NULL,
    active BOOLEAN DEFAULT 'false' NOT NULL,
    activated_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (list_version)
)
    """)
    op.execute("CREATE UNIQUE INDEX uq_universe_active ON universe_versions (active) WHERE active")
    op.execute("""
CREATE TABLE event_assessments (
    id SERIAL NOT NULL,
    event_revision_id INTEGER NOT NULL,
    input_digest VARCHAR(128) NOT NULL,
    provider VARCHAR(32) NOT NULL,
    model VARCHAR(128) NOT NULL,
    prompt_version VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL,
    probabilities JSONB NOT NULL,
    materiality NUMERIC(8, 6),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    assessed_at TIMESTAMP WITH TIME ZONE,
    request_id VARCHAR(255),
    budget_period VARCHAR(7),
    last_error TEXT,
    reserved_usd NUMERIC(18, 8) NOT NULL,
    cost_usd NUMERIC(18, 8) NOT NULL,
    input_payload JSONB NOT NULL,
    result JSONB NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (id, event_revision_id),
    CONSTRAINT uq_event_assessment_input UNIQUE (event_revision_id, input_digest,
        provider, model, prompt_version),
    CHECK (materiality IS NULL OR (materiality >= 0 AND materiality <= 3)),
    CHECK (reserved_usd >= 0 AND cost_usd >= 0),
    FOREIGN KEY(event_revision_id) REFERENCES event_revisions (id)
)
    """)
    op.execute("""
CREATE TABLE projection_runs (
    id SERIAL NOT NULL,
    cutoff TIMESTAMP WITH TIME ZONE NOT NULL,
    list_version VARCHAR(128) NOT NULL,
    previous_run_id INTEGER,
    score_version VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL,
    coverage JSONB NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
    completed_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(list_version) REFERENCES universe_versions (list_version),
    FOREIGN KEY(previous_run_id) REFERENCES projection_runs (id)
)
    """)
    op.execute("""
CREATE TABLE universe_members (
    list_version VARCHAR(128) NOT NULL,
    issuer_id VARCHAR(128) NOT NULL,
    rank INTEGER NOT NULL,
    ticker VARCHAR(16) NOT NULL,
    name VARCHAR(255) NOT NULL,
    industry VARCHAR(128) NOT NULL,
    market_cap NUMERIC(24, 2) NOT NULL,
    aliases JSONB NOT NULL,
    valuation_date DATE NOT NULL,
    market_entity_id INTEGER,
    PRIMARY KEY (list_version, issuer_id),
    UNIQUE (list_version, rank),
    UNIQUE (list_version, ticker),
    CHECK (rank > 0 AND rank <= 500),
    CHECK (market_cap > 0),
    FOREIGN KEY(list_version) REFERENCES universe_versions (list_version),
    FOREIGN KEY(market_entity_id) REFERENCES market_entities (id) ON DELETE SET NULL
)
    """)
    op.execute("""
CREATE TABLE run_items (
    run_id INTEGER NOT NULL,
    event_revision_id INTEGER NOT NULL,
    assessment_id INTEGER,
    evidence_ids JSONB NOT NULL,
    issuer_ids JSONB NOT NULL,
    payload JSONB NOT NULL,
    PRIMARY KEY (run_id, event_revision_id),
    FOREIGN KEY(assessment_id, event_revision_id)
        REFERENCES event_assessments (id, event_revision_id),
    FOREIGN KEY(run_id) REFERENCES projection_runs (id),
    FOREIGN KEY(event_revision_id) REFERENCES event_revisions (id),
    FOREIGN KEY(assessment_id) REFERENCES event_assessments (id)
)
    """)
    op.execute("""
CREATE TABLE theme_snapshots (
    run_id INTEGER NOT NULL,
    theme_id VARCHAR(128) NOT NULL,
    theme_version INTEGER NOT NULL,
    "window" VARCHAR(32) NOT NULL,
    payload JSONB NOT NULL,
    PRIMARY KEY (run_id, theme_id, theme_version, "window"),
    FOREIGN KEY(theme_id, theme_version) REFERENCES themes (id, version),
    FOREIGN KEY(run_id) REFERENCES projection_runs (id)
)
    """)
    op.execute("""
CREATE TABLE market_observations (
    id SERIAL NOT NULL,
    source_id INTEGER,
    source_identity VARCHAR(255) NOT NULL,
    provider_key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    fingerprint VARCHAR(64) NOT NULL,
    article_id INTEGER,
    article_revision INTEGER NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    excerpt TEXT,
    published_at TIMESTAMP WITH TIME ZONE,
    updated_at TIMESTAMP WITH TIME ZONE,
    observed_at TIMESTAMP WITH TIME ZONE NOT NULL,
    origin VARCHAR(255) NOT NULL,
    public BOOLEAN NOT NULL,
    eligible BOOLEAN NOT NULL,
    metadata_json JSONB NOT NULL,
    embedding VECTOR(1536),
    embedding_model VARCHAR(128),
    PRIMARY KEY (id),
    UNIQUE (source_identity, provider_key, revision),
    CHECK (revision > 0),
    FOREIGN KEY(source_id) REFERENCES sources (id) ON DELETE SET NULL,
    FOREIGN KEY(article_id) REFERENCES articles (id) ON DELETE SET NULL
)
    """)
    op.execute("CREATE INDEX ix_observations_known ON market_observations (observed_at)")
    op.execute("""
CREATE TABLE event_evidence (
    event_revision_id INTEGER NOT NULL,
    observation_id INTEGER NOT NULL,
    relationship VARCHAR(32) NOT NULL,
    passage TEXT,
    PRIMARY KEY (event_revision_id, observation_id),
    FOREIGN KEY(event_revision_id) REFERENCES event_revisions (id),
    FOREIGN KEY(observation_id) REFERENCES market_observations (id)
)
    """)
    op.execute("""
CREATE TABLE theme_companies (
    id SERIAL NOT NULL,
    theme_id VARCHAR(128) NOT NULL,
    theme_version INTEGER NOT NULL,
    issuer_id VARCHAR(128) NOT NULL,
    role VARCHAR(128) NOT NULL,
    observation_id INTEGER NOT NULL,
    valid_from TIMESTAMP WITH TIME ZONE NOT NULL,
    valid_until TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id),
    FOREIGN KEY(theme_id, theme_version) REFERENCES themes (id, version),
    FOREIGN KEY(observation_id) REFERENCES market_observations (id)
)
    """)
    op.execute("""
CREATE TABLE theme_events (
    theme_id VARCHAR(128) NOT NULL,
    theme_version INTEGER NOT NULL,
    event_revision_id INTEGER NOT NULL,
    observation_id INTEGER NOT NULL,
    passage TEXT NOT NULL,
    PRIMARY KEY (theme_id, theme_version, event_revision_id),
    FOREIGN KEY(theme_id, theme_version) REFERENCES themes (id, version),
    FOREIGN KEY(event_revision_id) REFERENCES event_revisions (id),
    FOREIGN KEY(observation_id) REFERENCES market_observations (id)
)
    """)
    op.execute("""
CREATE TABLE event_issuers (
    event_revision_id INTEGER NOT NULL,
    issuer_id VARCHAR(128) NOT NULL,
    observation_id INTEGER NOT NULL,
    relationship VARCHAR(32) NOT NULL,
    PRIMARY KEY (event_revision_id, issuer_id),
    FOREIGN KEY(event_revision_id, observation_id)
        REFERENCES event_evidence (event_revision_id, observation_id),
    FOREIGN KEY(event_revision_id) REFERENCES event_revisions (id)
)
    """)

    op.execute(
        "CREATE UNIQUE INDEX uq_projection_publication ON projection_runs "
        "(cutoff, score_version, coalesce(previous_run_id, 0))"
    )


def downgrade() -> None:
    op.drop_table("event_issuers")
    op.drop_table("theme_events")
    op.drop_table("theme_companies")
    op.drop_table("event_evidence")
    op.drop_table("market_observations")
    op.drop_table("theme_snapshots")
    op.drop_table("run_items")
    op.drop_table("universe_members")
    op.drop_table("projection_runs")
    op.drop_table("event_assessments")
    op.drop_table("universe_versions")
    op.drop_table("themes")
    op.drop_table("source_cursors")
    op.drop_table("research_budgets")
    op.drop_table("event_revisions")
