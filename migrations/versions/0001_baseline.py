"""Baseline: runs, collection_sessions, data_gaps (SPEC §10.2, Stage 1 subset).

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-28
"""
from alembic import op

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE runs (
        run_id        text PRIMARY KEY,
        mode          text NOT NULL CHECK (mode IN ('backtest','replay','paper','demo','live')),
        git_commit    text,
        config_hash   text,
        model_hash    text,
        started_at    timestamptz NOT NULL DEFAULT now(),
        ended_at      timestamptz
    );
    CREATE TABLE collection_sessions (
        session_id     text PRIMARY KEY,
        started_at     timestamptz NOT NULL,
        ended_at       timestamptz,
        start_event_id text UNIQUE,
        settings       jsonb NOT NULL DEFAULT '{}'::jsonb,
        summary        jsonb
    );
    CREATE TABLE data_gaps (
        event_id    text PRIMARY KEY,
        session_id  text NOT NULL,
        kind        text NOT NULL,
        occurred_at timestamptz NOT NULL,
        details     jsonb NOT NULL DEFAULT '{}'::jsonb
    );
    CREATE INDEX data_gaps_time ON data_gaps (occurred_at);
    CREATE INDEX data_gaps_session ON data_gaps (session_id);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE data_gaps; DROP TABLE collection_sessions; DROP TABLE runs;")
