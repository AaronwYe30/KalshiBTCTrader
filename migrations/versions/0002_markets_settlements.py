"""Stage 2: markets, settlement_specs, settlement_checks (SPEC §10.2).

Revision ID: 0002_markets_settlements
Revises: 0001_baseline
Create Date: 2026-11-29
"""
from alembic import op

revision = "0002_markets_settlements"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE settlement_specs (
        rule_version  text PRIMARY KEY,
        series        text NOT NULL,
        description   text NOT NULL,
        verified_at   timestamptz NOT NULL,
        evidence      text NOT NULL
    );
    INSERT INTO settlement_specs VALUES (
        'KXBTC15M-v1', 'KXBTC15M',
        'Mean of the 60 whole-second BRTI values stamped T-60s..T-1s ([T-60s, T)), rounded half-up to 2 decimals; YES iff value >= target; target = previous market expiration value',
        '2026-11-28T00:00:00Z',
        'docs/VERIFIED_FACTS.md 1.10, 1.11; docs/SETTLEMENT_SPEC.md §2');

    CREATE TABLE markets (
        ticker            text PRIMARY KEY,
        series            text NOT NULL,
        open_time         timestamptz NOT NULL,
        close_time        timestamptz NOT NULL,
        floor_strike      numeric,
        expiration_value  numeric,
        result            text CHECK (result IN ('yes','no') OR result IS NULL),
        strike_type       text,
        rules_hash        text,
        status            text,
        updated_at        timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX markets_close ON markets (close_time);

    CREATE TABLE settlement_checks (
        id               bigserial PRIMARY KEY,
        run_at           timestamptz NOT NULL DEFAULT now(),
        ticker           text NOT NULL REFERENCES markets(ticker),
        rule_version     text NOT NULL REFERENCES settlement_specs(rule_version),
        status           text NOT NULL CHECK (status IN ('match','mismatch','incomplete_capture','not_settled')),
        computed         numeric,
        official         numeric,
        n_ticks          int NOT NULL,
        missing_seconds  int NOT NULL,
        sources          jsonb NOT NULL DEFAULT '{}'::jsonb,
        target_status    text,
        target_local     text,
        notes            jsonb NOT NULL DEFAULT '[]'::jsonb
    );
    CREATE INDEX settlement_checks_ticker ON settlement_checks (ticker, run_at);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE settlement_checks; DROP TABLE markets; DROP TABLE settlement_specs;")
