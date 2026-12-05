
-- Migration: EPCIS Processing Lease
-- Purpose: Support processing ownership and lease expiry.
-- Safe to execute more than once.

BEGIN;

-- Track when EPCIS event processing started.
ALTER TABLE epcis_inbox
ADD COLUMN IF NOT EXISTS processing_started_at
TIMESTAMPTZ NULL;

-- Track processing lease expiration.
ALTER TABLE epcis_inbox
ADD COLUMN IF NOT EXISTS lease_expires_at
TIMESTAMPTZ NULL;

-- Support efficient processing lease recovery queries.
CREATE INDEX IF NOT EXISTS
ix_epcis_inbox_processing_lease
ON epcis_inbox (status, lease_expires_at);

COMMIT;
