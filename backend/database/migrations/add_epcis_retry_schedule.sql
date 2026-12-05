
-- Migration: EPCIS Retry Schedule
-- Purpose: Store the next retry timestamp for EPCIS events.
-- Safe to execute more than once.

BEGIN;

ALTER TABLE epcis_inbox
ADD COLUMN IF NOT EXISTS next_retry_at
TIMESTAMPTZ NULL;

-- Existing database may already have an equivalent index
-- named ix_epcis_inbox_next_retry.
CREATE INDEX IF NOT EXISTS
ix_epcis_inbox_retry_schedule
ON epcis_inbox (status, next_retry_at);

COMMIT;
