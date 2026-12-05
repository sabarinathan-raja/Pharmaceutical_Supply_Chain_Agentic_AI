
import json
import logging
import re

from datetime import timedelta
from typing import Any

from fastapi import (
    APIRouter,
    HTTPException,
    Request,
    Header,
    Depends,
    status,
)
from pydantic import BaseModel, Field

from backend.core.permissions import require_permission

from backend.domain.services.epcis_reliability import (
    receive_event,
    get_inbox_event,
    get_dlq_events,
    replay_dlq_event,
    get_quarantined_events,
    get_quarantined_event_details,
    utc_now,
)

from backend.domain.services.epcis_pipeline import (
    process_inbox_event,
    process_dlq_event,
)

from backend.domain.services.epcis_retry_worker import (
    process_pending_retries,
)

from backend.domain.services.epcis_lease_service import (
    recover_expired_processing_events,
)

from backend.domain.services.epcis_batch_service import (
    prepare_batch,
)

from backend.domain.services.epcis_correction_service import (
    submit_corrected_payload,
)

from backend.domain.services.epcis_correction_worker import (
    replay_corrected_payload,
)

from backend.domain.services.epcis_correction_audit import (
    get_correction_audit,
)

from backend.domain.services.epcis_correction_recovery import (
    recover_stuck_corrections,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/events",
    tags=["EPCIS Events"],
)


class ReplayRequest(BaseModel):
    dlq_id: str = Field(
        min_length=1,
        max_length=64,
    )


class CorrectionRequest(BaseModel):
    dlq_id: str = Field(
        min_length=1,
        max_length=64,
    )
    corrected_payload: dict
    correction_reason: str = Field(
        min_length=5,
        max_length=2000,
    )


# ==================================================
# DUPLICATE EVENT STATE RESOLUTION
# ==================================================

def resolve_duplicate_event(ingestion: dict) -> dict:
    """
    Return the existing inbox state for a duplicate event.

    Never process a duplicate directly.
    Recovery is delegated to the retry worker.
    """

    idempotency_key = ingestion.get("idempotency_key")

    if not idempotency_key:
        raise HTTPException(
            status_code=500,
            detail="Duplicate ingestion result has no idempotency key",
        )

    existing = get_inbox_event(idempotency_key)

    if existing is None:
        logger.error(
            "Duplicate event inbox record not found: %s",
            idempotency_key,
        )
        raise HTTPException(
            status_code=500,
            detail="Duplicate inbox record could not be located",
        )

    existing_status = existing.get("status")
    now = utc_now()

    if existing_status == "COMPLETED":
        processing_status = "ALREADY_COMPLETED"
        message = "Event was already processed successfully"

    elif existing_status == "PROCESSING":
        lease_expires_at = existing.get("lease_expires_at")

        if lease_expires_at is not None and lease_expires_at <= now:
            processing_status = "RECOVERY_PENDING"
            message = "Processing lease expired; retry worker can recover the event"
        else:
            processing_status = "IN_PROGRESS"
            message = "Event is currently being processed"

    elif existing_status == "RECEIVED":
        processing_status = "RECOVERY_PENDING"
        message = (
            "Event is still in RECEIVED state; retry worker will "
            "claim it after the stale-event grace period"
        )

    elif existing_status == "RETRY_PENDING":
        processing_status = "RETRY_PENDING"
        message = "Event is waiting for its scheduled retry"

    elif existing_status in {"DLQ", "QUARANTINED"}:
        processing_status = existing_status
        message = "Event requires the corresponding DLQ or review workflow"

    else:
        processing_status = existing_status or "UNKNOWN"
        message = "Existing event state returned without reprocessing"

    return {
        "status": "DUPLICATE",
        "ingestion": ingestion,
        "processing": {
            "status": processing_status,
            "existing_status": existing_status,
            "idempotency_key": idempotency_key,
            "retry_count": existing.get("retry_count", 0),
            "fencing_token": existing.get("fencing_token", 0),
            "message": message,
        },
    }


# ==================================================
# 1. SINGLE EPCIS EVENT INGESTION
# ==================================================

@router.post(
    "/epcis",
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_epcis_event(
    request: Request,
    x_partner_id: str = Header(...),
    x_event_version: str = Header(default="2.0"),
    x_event_id: str | None = Header(default=None),
    x_correlation_id: str | None = Header(default=None),
):
    raw_payload = await request.body()

    if not raw_payload:
        raise HTTPException(
            status_code=400,
            detail="Empty EPCIS event payload",
        )

    try:
        payload = json.loads(raw_payload)

    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON payload",
        ) from exc

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=422,
            detail="EPCIS event must be a JSON object",
        )

    event_id = (
        x_event_id
        or payload.get("eventID")
        or payload.get("id")
    )

    if not event_id:
        raise HTTPException(
            status_code=422,
            detail="EPCIS event ID is required",
        )

    source_metadata = {
        "content_type": request.headers.get("content-type"),
        "correlation_id": x_correlation_id,
        "source_ip": (
            request.client.host
            if request.client
            else None
        ),
        "payload_type": "EPCIS_SINGLE_EVENT",
    }

    try:
        ingestion = receive_event(
            partner_id=x_partner_id,
            event_id=event_id,
            event_version=x_event_version,
            raw_payload=raw_payload,
            source_metadata=source_metadata,
        )

        ingestion_status = ingestion.get("status")

        if ingestion_status == "DUPLICATE":
            return resolve_duplicate_event(ingestion)

        if ingestion_status == "QUARANTINED":
            raise HTTPException(
                status_code=409,
                detail=ingestion,
            )

        if ingestion_status != "ACCEPTED":
            raise HTTPException(
                status_code=500,
                detail="Unexpected ingestion result",
            )

        processing = process_inbox_event(
            ingestion["idempotency_key"]
        )

        if processing.get("status") == "QUARANTINED":
            raise HTTPException(
                status_code=409,
                detail={
                    "status": "QUARANTINED",
                    "ingestion": ingestion,
                    "processing": processing,
                    "message": "EPCIS event requires human review",
                },
            )

        return {
            "status": "ACCEPTED",
            "ingestion": ingestion,
            "processing": processing,
        }

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception("EPCIS event processing failed")

        raise HTTPException(
            status_code=500,
            detail="EPCIS event processing failed",
        ) from exc


# ==================================================
# 2. EPCIS BATCH INGESTION
# ==================================================

@router.post(
    "/epcis/batch",
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_epcis_batch(
    request: Request,
    x_partner_id: str = Header(...),
    x_event_version: str = Header(default="2.0"),
    x_correlation_id: str | None = Header(default=None),
):
    raw_payload = await request.body()

    if not raw_payload:
        raise HTTPException(
            status_code=400,
            detail="Empty EPCIS batch payload",
        )

    try:
        batch = prepare_batch(
            raw_payload=raw_payload,
            event_version=x_event_version,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    source_metadata = {
        "content_type": request.headers.get("content-type"),
        "correlation_id": x_correlation_id,
        "source_ip": (
            request.client.host
            if request.client
            else None
        ),
        "payload_type": "EPCIS_BATCH",
        "event_count": batch["event_count"],
    }

    try:
        ingestion = receive_event(
            partner_id=x_partner_id,
            event_id=batch["batch_id"],
            event_version=x_event_version,
            raw_payload=batch["raw_payload"],
            source_metadata=source_metadata,
        )

        ingestion_status = ingestion.get("status")

        if ingestion_status == "DUPLICATE":
            duplicate_result = resolve_duplicate_event(
                ingestion
            )

            return {
                "batch_id": batch["batch_id"],
                "event_count": batch["event_count"],
                **duplicate_result,
            }

        if ingestion_status == "QUARANTINED":
            raise HTTPException(
                status_code=409,
                detail=ingestion,
            )

        if ingestion_status != "ACCEPTED":
            raise HTTPException(
                status_code=500,
                detail="Unexpected batch ingestion result",
            )

        processing = process_inbox_event(
            ingestion["idempotency_key"]
        )

        if processing.get("status") == "QUARANTINED":
            raise HTTPException(
                status_code=409,
                detail={
                    "status": "QUARANTINED",
                    "batch_id": batch["batch_id"],
                    "ingestion": ingestion,
                    "processing": processing,
                    "message": "EPCIS batch requires human review",
                },
            )

        return {
            "status": processing.get("status", "ACCEPTED"),
            "batch_id": batch["batch_id"],
            "event_count": batch["event_count"],
            "ingestion": ingestion,
            "processing": processing,
        }

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception(
            "EPCIS batch ingestion or processing failed"
        )

        raise HTTPException(
            status_code=500,
            detail="EPCIS batch processing failed",
        ) from exc


# ==================================================


# ==================================================
# 3. INBOX LOOKUP (READ ONLY)
# ==================================================

@router.get("/inbox/{idempotency_key}")
def get_inbox_event_by_key(
    idempotency_key: str,
    current_user=Depends(
        require_permission("events:inbox:read")
    ),
):
    """Return a safe, read-only view of one EPCIS inbox record."""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", idempotency_key):
        raise HTTPException(
            status_code=422,
            detail="Idempotency key must be a 64-character hexadecimal value",
        )

    try:
        event = get_inbox_event(idempotency_key.lower())
        if event is None:
            raise HTTPException(status_code=404, detail="Inbox event not found")

        safe_fields = (
            "id", "idempotency_key", "partner_id", "event_id",
            "event_version", "status", "retry_count", "last_error",
            "received_at", "updated_at", "next_retry_at",
            "processing_started_at", "lease_expires_at", "fencing_token",
        )
        result = {}
        for field in safe_fields:
            value = event.get(field)
            if hasattr(value, "isoformat"):
                value = value.isoformat()
            result[field] = value

        return {"status": "SUCCESS", "event": result}

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unable to retrieve EPCIS inbox event")
        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve inbox event",
        ) from exc


# 3. DLQ
# ==================================================

@router.get("/dlq")
def list_dead_letter_events(
    current_user=Depends(
        require_permission("events:dlq:read")
    ),
):
    try:
        events = get_dlq_events()

        return {
            "status": "SUCCESS",
            "count": len(events),
            "events": events,
        }

    except Exception as exc:
        logger.exception("Unable to retrieve DLQ events")

        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve DLQ events",
        ) from exc


@router.post("/replay")
def replay_dead_letter_event(
    payload: ReplayRequest,
    current_user=Depends(
        require_permission("events:replay")
    ),
):
    try:
        result = process_dlq_event(payload.dlq_id)
        if result.get("status") == "QUARANTINED":
            raise HTTPException(
                status_code=409,
                detail=(
                    "This event is quarantined. Submit a corrected payload "
                    "through the quarantine correction workflow."
                ),
            )
        return result

    except HTTPException:
        raise

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception("EPCIS replay failed")

        raise HTTPException(
            status_code=500,
            detail="EPCIS replay failed",
        ) from exc


# ==================================================
# 4. RETRY WORKER
# ==================================================

@router.post("/retry")
def retry_pending_events(
    limit: int = 20,
    current_user=Depends(
        require_permission("events:retry")
    ),
):
    try:
        return process_pending_retries(limit=limit)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception("EPCIS retry worker failed")

        raise HTTPException(
            status_code=500,
            detail="EPCIS retry processing failed",
        ) from exc


@router.post("/recover-expired")
def recover_expired_events(
    limit: int = 50,
    current_user=Depends(
        require_permission("events:recover")
    ),
):
    try:
        return recover_expired_processing_events(
            limit=limit
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception(
            "EPCIS processing recovery failed"
        )

        raise HTTPException(
            status_code=500,
            detail="EPCIS recovery failed",
        ) from exc


# ==================================================
# 5. QUARANTINE
# ==================================================

@router.get("/quarantine")
def list_quarantined_events(
    current_user=Depends(
        require_permission("events:quarantine:read")
    ),
):
    try:
        events = get_quarantined_events()

        return {
            "status": "SUCCESS",
            "count": len(events),
            "events": events,
        }

    except Exception as exc:
        logger.exception(
            "Unable to retrieve quarantined EPCIS events"
        )

        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve quarantined events",
        ) from exc


@router.get("/quarantine/{dlq_id}")
def get_quarantined_event(
    dlq_id: str,
    current_user=Depends(
        require_permission("events:quarantine:read")
    ),
):
    try:
        event = get_quarantined_event_details(dlq_id)

        if event is None:
            raise HTTPException(
                status_code=404,
                detail="Quarantined event not found",
            )

        return {
            "status": "SUCCESS",
            "event": event,
        }

    except HTTPException:
        raise

    except Exception as exc:
        logger.exception(
            "Unable to retrieve quarantined event details"
        )

        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve quarantined event",
        ) from exc


# ==================================================
# 6. EPCIS CORRECTION
# ==================================================

@router.post("/quarantine/correct")
def submit_epcis_correction(
    payload: CorrectionRequest,
    current_user=Depends(
        require_permission("events:correct")
    ),
):
    try:
        corrected_bytes = json.dumps(
            payload.corrected_payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")

        return submit_corrected_payload(
            dlq_id=payload.dlq_id,
            corrected_payload=corrected_bytes,
            correction_reason=payload.correction_reason,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception(
            "EPCIS correction submission failed"
        )

        raise HTTPException(
            status_code=500,
            detail="Unable to submit corrected EPCIS payload",
        ) from exc


@router.post(
    "/quarantine/corrections/{correction_id}/replay"
)
def replay_corrected_epcis_event(
    correction_id: str,
    current_user=Depends(
        require_permission("events:correct")
    ),
):
    try:
        return replay_corrected_payload(correction_id)

    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        logger.exception(
            "Corrected EPCIS replay API failed"
        )

        raise HTTPException(
            status_code=500,
            detail="Corrected EPCIS replay failed",
        ) from exc


@router.get(
    "/quarantine/corrections/{correction_id}/audit"
)
def get_epcis_correction_audit(
    correction_id: str,
    current_user=Depends(
        require_permission("events:correct")
    ),
):
    try:
        records = get_correction_audit(correction_id)

        return {
            "status": "SUCCESS",
            "correction_id": correction_id,
            "count": len(records),
            "audit_trail": records,
        }

    except Exception as exc:
        logger.exception(
            "Unable to retrieve correction audit"
        )

        raise HTTPException(
            status_code=500,
            detail="Unable to retrieve correction audit",
        ) from exc
