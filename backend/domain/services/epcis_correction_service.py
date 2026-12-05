
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import (
    MetaData,
    Table,
    Column,
    String,
    Text,
    LargeBinary,
    DateTime,
    select,
    insert,
    create_engine,
)

from backend.domain.services.epcis_reliability import (
    engine,
    epcis_dlq,
    receive_event,
)
from backend.domain.services.epcis_correction_audit import (
    record_correction_audit,
)

metadata = MetaData()

epcis_corrections = Table(
    "epcis_corrections",
    metadata,

    Column("correction_id", String(64), primary_key=True),
    Column("original_dlq_id", String(64), nullable=False),
    Column("partner_id", String(128), nullable=True),
    Column("original_event_id", String(256), nullable=False),
    Column("corrected_payload_hash", String(64), nullable=False),
    Column("corrected_payload", LargeBinary, nullable=False),
    Column("correction_reason", Text, nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("processing_started_at",
    DateTime(timezone=True),
    nullable=True,),
)   


def initialize_correction_table():
    metadata.create_all(engine)

    return {
        "status": "READY",
        "table": "epcis_corrections",
    }


def submit_corrected_payload(
    dlq_id: str,
    corrected_payload: bytes,
    correction_reason: str,
):
    if not isinstance(corrected_payload, bytes) or not corrected_payload:
        raise ValueError("Corrected payload must be non-empty bytes")

    if not correction_reason or not correction_reason.strip():
        raise ValueError("Correction reason is required")

    try:
        parsed = json.loads(corrected_payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Corrected payload must be valid UTF-8 JSON") from exc

    if not isinstance(parsed, dict):
        raise ValueError("Corrected payload must be a JSON object")

    from backend.domain.services.epcis_validation_service import (
        validate_epcis_payload,
    )

    validation = validate_epcis_payload(corrected_payload)

    with engine.connect() as connection:
        original = connection.execute(
            select(epcis_dlq).where(
                epcis_dlq.c.dlq_id == dlq_id
            )
        ).mappings().one_or_none()

    if original is None:
        raise ValueError("Original quarantined event not found")

    if original["status"] not in {"QUARANTINED", "PENDING_REPLAY"}:
        raise ValueError(
            "Only quarantined or pending events can be corrected"
        )

    if validation["event_count"] != 1:
        raise ValueError(
            "This correction endpoint accepts exactly one event"
        )

    corrected_event_id = validation["events"][0]["event_id"]

    if corrected_event_id != original["event_id"]:
        raise ValueError(
            "Corrected event must retain the original event ID"
        )

    payload_hash = hashlib.sha256(corrected_payload).hexdigest()

    correction_id = hashlib.sha256(
        f"{dlq_id}:{payload_hash}".encode("utf-8")
    ).hexdigest()

    now = datetime.now(timezone.utc)

    with engine.begin() as connection:
        existing = connection.execute(
            select(epcis_corrections).where(
                epcis_corrections.c.correction_id == correction_id
            )
        ).mappings().one_or_none()

        if existing:
            return {
                "status": "ALREADY_SUBMITTED",
                "correction_id": correction_id,
            }

        connection.execute(
            insert(epcis_corrections).values(
                correction_id=correction_id,
                original_dlq_id=dlq_id,
                partner_id=original["partner_id"],
                original_event_id=original["event_id"],
                corrected_payload_hash=payload_hash,
                corrected_payload=corrected_payload,
                correction_reason=correction_reason.strip(),
                status="VALIDATED",
                created_at=now,
            )
        )
        record_correction_audit(
         correction_id=correction_id,
         action="CORRECTION_SUBMITTED",
         actor="API_USER",
         reason=correction_reason,
         details={
             "original_dlq_id": dlq_id,
             "event_id": corrected_event_id,
             "payload_hash": payload_hash,
         },
        )
    return {
        "status": "CORRECTION_ACCEPTED",
        "correction_id": correction_id,
        "original_dlq_id": dlq_id,
        "event_id": corrected_event_id,
        "payload_hash": payload_hash,
        "validation": validation,
        "message": "Corrected payload saved. Processing has not started.",
    }
