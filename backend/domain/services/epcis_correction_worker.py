
import logging
from datetime import datetime, timezone

from sqlalchemy import select, update

from backend.domain.services.epcis_reliability import (
    engine,
    epcis_dlq,
    epcis_inbox,
)

from backend.domain.services.epcis_correction_service import (
    epcis_corrections,
    initialize_correction_table,
)

from backend.domain.services.epcis_processing_service import (
    process_epcis_payload,
)

from backend.domain.services.epcis_correction_audit import (
    record_correction_audit,
)

logger = logging.getLogger(__name__)


def replay_corrected_payload(correction_id: str) -> dict:
    """
    Safely replay a validated correction.

    Uses an atomic database claim to prevent two workers
    from processing the same correction simultaneously.
    """

    initialize_correction_table()

    # STEP 1: Atomically claim the correction.
    processing_time = datetime.now(timezone.utc)

    with engine.begin() as connection:
        claim = connection.execute(
            update(epcis_corrections)
            .where(
                epcis_corrections.c.correction_id == correction_id,
                epcis_corrections.c.status.in_(
                    ["VALIDATED", "RETRY_PENDING"]
                ),
            )
            .values(
                status="PROCESSING",
                processing_started_at=processing_time,
            )
        )

        if claim.rowcount != 1:
            current = connection.execute(
                select(epcis_corrections.c.status).where(
                    epcis_corrections.c.correction_id == correction_id
                )
            ).scalar_one_or_none()

            if current is None:
                raise ValueError("Correction record not found")

            if current == "COMPLETED":
                return {
                    "status": "ALREADY_COMPLETED",
                    "correction_id": correction_id,
                }

            return {
                "status": "ALREADY_CLAIMED",
                "correction_id": correction_id,
                "current_status": current,
            }

        correction = connection.execute(
            select(epcis_corrections).where(
                epcis_corrections.c.correction_id == correction_id
            )
        ).mappings().one()

    # STEP 2: Record replay start.
    # If audit fails, release the claim and do not process the payload.
    try:
        record_correction_audit(
            correction_id=correction_id,
            action="REPLAY_STARTED",
            actor="SYSTEM_WORKER",
            details={
                "original_dlq_id": correction["original_dlq_id"],
                "event_id": correction["original_event_id"],
                "processing_started_at": processing_time.isoformat(),
            },
        )

    except Exception as exc:
        logger.exception(
            "Replay start audit failed: %s",
            correction_id,
        )

        with engine.begin() as connection:
            connection.execute(
                update(epcis_corrections)
                .where(
                    epcis_corrections.c.correction_id == correction_id,
                    epcis_corrections.c.status == "PROCESSING",
                )
                .values(
                    status="RETRY_PENDING",
                    processing_started_at=None,
                )
            )

        # Best-effort failure audit.
        try:
            record_correction_audit(
                correction_id=correction_id,
                action="REPLAY_FAILED",
                actor="SYSTEM_WORKER",
                reason=str(exc),
                details={
                    "event_id": correction["original_event_id"],
                    "stage": "REPLAY_STARTED_AUDIT",
                },
            )
        except Exception:
            logger.exception(
                "Unable to record replay start failure audit: %s",
                correction_id,
            )

        raise

    # STEP 3: Verify the original DLQ identity, then use the dedicated
    # correction-authorized processing path.
    try:
        with engine.connect() as connection:
            original_dlq = connection.execute(
                select(epcis_dlq).where(
                    epcis_dlq.c.dlq_id == correction["original_dlq_id"]
                )
            ).mappings().one_or_none()

        if original_dlq is None:
            raise ValueError("Original DLQ record not found")

        if original_dlq["status"] not in {"QUARANTINED", "PENDING_REPLAY"}:
            raise ValueError(
                "Original DLQ record is not eligible for correction replay"
            )

        if (
            original_dlq["event_id"] != correction["original_event_id"]
            or original_dlq["partner_id"] != correction["partner_id"]
        ):
            raise ValueError(
                "Correction identity does not match the original DLQ record"
            )

        result = process_epcis_payload(
            raw_payload=correction["corrected_payload"],
            partner_id=correction["partner_id"],
            event_version=original_dlq["event_version"],
            correction_context={
                "correction_id": correction_id,
                "original_dlq_id": correction["original_dlq_id"],
                "event_id": correction["original_event_id"],
                "partner_id": correction["partner_id"],
                "event_version": original_dlq["event_version"],
                "corrected_payload_hash": correction["corrected_payload_hash"],
            },
        )

        processing_status = (
            result.get("status")
            if isinstance(result, dict)
            else None
        )

        if processing_status not in {
            "COMPLETED",
            "SUCCESS",
            "PROCESSED",
        }:
            raise RuntimeError(
                "Corrected EPCIS payload processor did not confirm success: "
                f"{processing_status or 'UNKNOWN'}"
            )

        completed_at = datetime.now(timezone.utc)

        # STEP 4: Update correction, DLQ and inbox atomically.
        with engine.begin() as connection:

            original_idempotency_key = connection.execute(
                select(epcis_dlq.c.idempotency_key).where(
                    epcis_dlq.c.dlq_id == correction["original_dlq_id"]
                )
            ).scalar_one_or_none()

            if original_idempotency_key is None:
                raise RuntimeError(
                    "Original DLQ record or idempotency key not found"
                )

            correction_update = connection.execute(
                update(epcis_corrections)
                .where(
                    epcis_corrections.c.correction_id == correction_id,
                    epcis_corrections.c.status == "PROCESSING",
                )
                .values(
                    status="COMPLETED",
                    processing_started_at=None,
                )
            )

            if correction_update.rowcount != 1:
                raise RuntimeError(
                    "Correction status update failed during replay completion"
                )

            dlq_update = connection.execute(
                update(epcis_dlq)
                .where(
                    epcis_dlq.c.dlq_id == correction["original_dlq_id"]
                )
                .values(
                    status="CORRECTED_REPLAYED",
                    replayed_at=completed_at,
                    processing_started_at=None,
                    lease_expires_at=None,
                    next_retry_at=None,
                )
            )

            if dlq_update.rowcount != 1:
                raise RuntimeError(
                    "Original DLQ record update failed during correction completion"
                )

            inbox_update = connection.execute(
                update(epcis_inbox)
                .where(
                    epcis_inbox.c.idempotency_key
                    == original_idempotency_key
                )
                .values(
                    status="COMPLETED",
                    last_error=None,
                    updated_at=completed_at,
                    next_retry_at=None,
                    processing_started_at=None,
                    lease_expires_at=None,
                )
            )

            if inbox_update.rowcount != 1:
                raise RuntimeError(
                    "Original inbox record update failed during correction completion"
                )

        # STEP 5: Completion audit is best-effort.
        # Audit failure must not reverse an already committed replay.
        audit_warning = None

        try:
            record_correction_audit(
                correction_id=correction_id,
                action="REPLAY_COMPLETED",
                actor="SYSTEM_WORKER",
                details={
                    "event_id": correction["original_event_id"],
                    "processing_result": result.get("status"),
                    "completed_at": completed_at.isoformat(),
                },
            )

        except Exception as audit_exc:
            audit_warning = str(audit_exc)

            logger.exception(
                "Replay succeeded but completion audit failed: %s",
                correction_id,
            )

        response = {
            "status": "COMPLETED",
            "correction_id": correction_id,
            "original_dlq_id": correction["original_dlq_id"],
            "event_id": correction["original_event_id"],
            "processing_result": result,
            "replayed_at": completed_at.isoformat(),
        }

        if audit_warning is not None:
            response["audit_warning"] = audit_warning

        return response

    except Exception as exc:
        logger.exception(
            "Corrected EPCIS replay failed: %s",
            correction_id,
        )

        # STEP 6: Make it available for controlled retry.
        with engine.begin() as connection:
            connection.execute(
                update(epcis_corrections)
                .where(
                    epcis_corrections.c.correction_id == correction_id,
                    epcis_corrections.c.status == "PROCESSING",
                )
                .values(
                    status="RETRY_PENDING",
                    processing_started_at=None,
                )
            )

        # STEP 7: Record failure on a best-effort basis.
        try:
            record_correction_audit(
                correction_id=correction_id,
                action="REPLAY_FAILED",
                actor="SYSTEM_WORKER",
                reason=str(exc),
                details={
                    "event_id": correction["original_event_id"],
                },
            )

        except Exception:
            logger.exception(
                "Unable to record replay failure audit: %s",
                correction_id,
            )

        raise
