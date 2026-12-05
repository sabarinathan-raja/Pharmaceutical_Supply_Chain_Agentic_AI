
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from backend.domain.services.epcis_reliability import engine

from backend.domain.services.epcis_correction_service import (
    epcis_corrections,
    initialize_correction_table,
)

from backend.domain.services.epcis_correction_audit import (
    record_correction_audit,
)

logger = logging.getLogger(__name__)


def recover_stuck_corrections(
    timeout_minutes: int = 15,
) -> dict:
    """
    Detect stale correction workers and move their records
    from PROCESSING to RETRY_PENDING.

    This function does not automatically replay corrections.
    """

    if timeout_minutes < 1:
        raise ValueError("timeout_minutes must be at least 1")

    initialize_correction_table()

    now = datetime.now(timezone.utc)

    cutoff_time = now - timedelta(
        minutes=timeout_minutes
    )

    recovered_ids = []

    # STEP 1: Find stale PROCESSING corrections.
    with engine.connect() as connection:
        stale_records = connection.execute(
            select(
                epcis_corrections.c.correction_id,
                epcis_corrections.c.processing_started_at,
            ).where(
                epcis_corrections.c.status == "PROCESSING",
                epcis_corrections.c.processing_started_at.is_not(None),
                epcis_corrections.c.processing_started_at <= cutoff_time,
            )
        ).mappings().all()

    # STEP 2: Atomically move stale records to RETRY_PENDING.
    for record in stale_records:
        correction_id = record["correction_id"]

        with engine.begin() as connection:
            result = connection.execute(
                update(epcis_corrections)
                .where(
                    epcis_corrections.c.correction_id == correction_id,
                    epcis_corrections.c.status == "PROCESSING",
                    epcis_corrections.c.processing_started_at
                    <= cutoff_time,
                )
                .values(
                    status="RETRY_PENDING",
                    processing_started_at=None,
                )
            )

            if result.rowcount == 1:
                recovered_ids.append(correction_id)

    # STEP 3: Record recovery audit events.
    for correction_id in recovered_ids:
        try:
            record_correction_audit(
                correction_id=correction_id,
                action="RECOVERY_MARKED_RETRY_PENDING",
                actor="SYSTEM_RECOVERY",
                details={
                    "timeout_minutes": timeout_minutes,
                    "recovered_at": now.isoformat(),
                },
            )
        except Exception:
            logger.exception(
                "Failed to record recovery audit for %s",
                correction_id,
            )

    return {
        "status": "SUCCESS",
        "checked_count": len(stale_records),
        "recovered_count": len(recovered_ids),
        "correction_ids": recovered_ids,
        "cutoff_time": cutoff_time.isoformat(),
    }
