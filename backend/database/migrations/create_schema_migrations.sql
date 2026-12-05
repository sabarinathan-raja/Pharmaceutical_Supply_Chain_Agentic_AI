
-- Migration Tracking
-- Purpose: Track application database migrations independently
-- from LangGraph checkpoint migrations.

BEGIN;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version VARCHAR(100) PRIMARY KEY,
    migration_name VARCHAR(255) NOT NULL,
    checksum VARCHAR(128) NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    execution_time_ms INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS ix_schema_migrations_applied_at
ON schema_migrations(applied_at);

-- Record the existing database as the initial baseline.
-- This does not execute or modify any historical migration.
INSERT INTO schema_migrations (
    version,
    migration_name,
    checksum,
    execution_time_ms
)
VALUES (
    '000_baseline',
    'Existing Pharmaceutical Supply Chain Database Baseline',
    'BASELINE_EXISTING_SCHEMA',
    0
)
ON CONFLICT (version) DO NOTHING;

COMMIT;
