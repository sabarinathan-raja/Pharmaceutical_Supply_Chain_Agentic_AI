
"""
EPCIS Processing Lease Recovery

Returns expired PROCESSING events
to the retry queue.
"""

from datetime import datetime, timezone

from sqlalchemy import select, update

from backend.domain.services.epcis_reliability import (
    engine,
    epcis_inbox,
    utc_now,
)


def recover_expired_processing_events(
    limit: int = 50,
):
    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")

    now = datetime.now(timezone.utc)
    recovered_keys = []

    with engine.begin() as connection:

        rows = connection.execute(
            select(epcis_inbox.c.idempotency_key)
            .where(
                epcis_inbox.c.status == "PROCESSING",
                epcis_inbox.c.lease_expires_at.is_not(None),
                epcis_inbox.c.lease_expires_at <= now,
            )
            .order_by(
                epcis_inbox.c.lease_expires_at.asc()
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).mappings().all()

        for row in rows:

            key = row["idempotency_key"]

            result = connection.execute(
                update(epcis_inbox)
                .where(
                    epcis_inbox.c.idempotency_key == key,
                    epcis_inbox.c.status == "PROCESSING",
                    epcis_inbox.c.lease_expires_at <= now,
                )
                .values(
                    status="RETRY_PENDING",
                    next_retry_at=now,
                    processing_started_at=None,
                    lease_expires_at=None,
                    last_error="Processing lease expired",
                    updated_at=utc_now(),
                )
            )

            if result.rowcount == 1:
                recovered_keys.append(key)

    return {
        "status": "RECOVERY_COMPLETED",
        "recovered_count": len(recovered_keys),
        "recovered_events": recovered_keys,
    }
