
"""
EPCIS Retry Worker

Features:
- Claims due retry events
- Recovers stale RECEIVED events
- Recovers expired processing leases
- Uses PostgreSQL row locking
- Increments fencing token on every claim
- Passes fencing token through the pipeline
"""

import logging
from datetime import timedelta

from sqlalchemy import and_, or_, select, update, func

from backend.domain.services.epcis_reliability import (
    engine,
    epcis_inbox,
    utc_now,
)

from backend.domain.services.epcis_pipeline import (
    process_inbox_event,
)

logger = logging.getLogger(__name__)

LEASE_DURATION_SECONDS = 300

# A RECEIVED event must remain untouched during this grace period.
RECEIVED_STALE_AFTER_SECONDS = 60


def claim_pending_retries(limit: int = 20):
    """
    Atomically claim:
    1. Due RETRY_PENDING events.
    2. PROCESSING events with expired leases.
    3. RECEIVED events older than the grace period.

    Every successful claim increments fencing_token.

    Returns:
        List of dictionaries containing:
            idempotency_key
            fencing_token
    """

    if limit < 1 or limit > 100:
        raise ValueError("limit must be between 1 and 100")

    now = utc_now()

    stale_received_before = now - timedelta(
        seconds=RECEIVED_STALE_AFTER_SECONDS
    )

    lease_expiry = now + timedelta(
        seconds=LEASE_DURATION_SECONDS
    )

    claimed_events = []

    eligible_condition = or_(
        # Due retry events
        and_(
            epcis_inbox.c.status == "RETRY_PENDING",
            epcis_inbox.c.next_retry_at.is_not(None),
            epcis_inbox.c.next_retry_at <= now,
        ),

        # Expired processing leases
        and_(
            epcis_inbox.c.status == "PROCESSING",
            epcis_inbox.c.lease_expires_at.is_not(None),
            epcis_inbox.c.lease_expires_at <= now,
        ),

        # Stale RECEIVED events
        and_(
            epcis_inbox.c.status == "RECEIVED",
            epcis_inbox.c.received_at <= stale_received_before,
        ),
    )

    with engine.begin() as connection:

        rows = connection.execute(
            select(
                epcis_inbox.c.idempotency_key,
                epcis_inbox.c.fencing_token,
            )
            .where(eligible_condition)
            .order_by(
                epcis_inbox.c.received_at.asc(),
            )
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).mappings().all()

        for row in rows:

            key = row["idempotency_key"]

            old_token = row["fencing_token"] or 0
            new_token = old_token + 1

            result = connection.execute(
                update(epcis_inbox)
                .where(
                    epcis_inbox.c.idempotency_key == key,
                    epcis_inbox.c.fencing_token == old_token,
                    eligible_condition,
                )
                .values(
                    status="PROCESSING",
                    fencing_token=new_token,
                    processing_started_at=now,
                    lease_expires_at=lease_expiry,
                    updated_at=now,
                    next_retry_at=None,
                )
            )

            if result.rowcount == 1:

                claimed_events.append({
                    "idempotency_key": key,
                    "fencing_token": new_token,
                })

    return claimed_events


def process_claimed_event(
    idempotency_key: str,
    fencing_token: int,
):
    """
    Process one claimed event using its fencing token.
    """

    try:

        result = process_inbox_event(
            idempotency_key,
            fencing_token=fencing_token,
        )

        return {
            "idempotency_key": idempotency_key,
            "fencing_token": fencing_token,
            "result": result,
        }

    except Exception as exc:

        logger.exception(
            "EPCIS retry failed for %s",
            idempotency_key,
        )

        # Leave the lease for expiry recovery.
        # Do not overwrite state without verifying ownership.
        return {
            "idempotency_key": idempotency_key,
            "fencing_token": fencing_token,
            "status": "ERROR",
            "error": str(exc),
        }


def process_pending_retries(limit: int = 20):
    """
    Claim and process eligible EPCIS events.
    """

    claimed_events = claim_pending_retries(limit)

    results = []

    for event in claimed_events:

        results.append(
            process_claimed_event(
                idempotency_key=event["idempotency_key"],
                fencing_token=event["fencing_token"],
            )
        )

    return {
        "status": "COMPLETED",
        "claimed_count": len(claimed_events),
        "results": results,
    }


# ==================================================
# RETRY WORKER OPERATIONAL METRICS
# ==================================================

def get_retry_worker_stats():
    """
    Return operational metrics for EPCIS inbox events.
    """

    now = utc_now()

    stale_received_before = now - timedelta(
        seconds=RECEIVED_STALE_AFTER_SECONDS
    )

    with engine.connect() as connection:

        rows = connection.execute(
            select(
                epcis_inbox.c.status,
                func.count().label("event_count"),
            )
            .group_by(epcis_inbox.c.status)
        ).mappings().all()

        status_counts = {
            row["status"]: row["event_count"]
            for row in rows
        }

        expired_leases = connection.execute(
            select(
                func.count()
            ).select_from(epcis_inbox)
            .where(
                epcis_inbox.c.status == "PROCESSING",
                epcis_inbox.c.lease_expires_at.is_not(None),
                epcis_inbox.c.lease_expires_at <= now,
            )
        ).scalar_one()

        stale_received = connection.execute(
            select(
                func.count()
            ).select_from(epcis_inbox)
            .where(
                epcis_inbox.c.status == "RECEIVED",
                epcis_inbox.c.received_at <= stale_received_before,
            )
        ).scalar_one()

        total_events = sum(status_counts.values())

    return {
        "total_events": total_events,
        "received": status_counts.get("RECEIVED", 0),
        "stale_received": stale_received,
        "retry_pending": status_counts.get("RETRY_PENDING", 0),
        "processing": status_counts.get("PROCESSING", 0),
        "completed": status_counts.get("COMPLETED", 0),
        "dlq": status_counts.get("DLQ", 0),
        "dlq_pending": status_counts.get("DLQ_PENDING", 0),
        "quarantined": status_counts.get("QUARANTINED", 0),
        "expired_leases": expired_leases,
        "measured_at": now.isoformat(),
    }
