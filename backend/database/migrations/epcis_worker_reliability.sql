
-- Migration: EPCIS Worker Reliability
-- Purpose: Retry scheduling, processing leases,
-- and fencing-token protection.
-- Safe to execute more than once.

BEGIN;

ALTER TABLE epcis_inbox
ADD COLUMN IF NOT EXISTS next_retry_at
TIMESTAMPTZ NULL;

ALTER TABLE epcis_inbox
ADD COLUMN IF NOT EXISTS processing_started_at
TIMESTAMPTZ NULL;

ALTER TABLE epcis_inbox
ADD COLUMN IF NOT EXISTS lease_expires_at
TIMESTAMPTZ NULL;

ALTER TABLE epcis_inbox
ADD COLUMN IF NOT EXISTS fencing_token
BIGINT NOT NULL DEFAULT 0;

-- Retry scheduling index.
CREATE INDEX IF NOT EXISTS
ix_epcis_inbox_retry_schedule
ON epcis_inbox (status, next_retry_at);

-- Processing lease index.
CREATE INDEX IF NOT EXISTS
ix_epcis_inbox_processing_lease
ON epcis_inbox (status, lease_expires_at);

COMMIT;
