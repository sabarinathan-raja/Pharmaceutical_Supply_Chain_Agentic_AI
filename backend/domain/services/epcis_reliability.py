import hashlib
import inspect
import json
import logging
from sqlalchemy import BigInteger
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4
from backend.domain.exceptions import EPCISPayloadConflictError
from sqlalchemy import (
    Column,
    DateTime,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    Text,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from backend.database.connection import Base, engine
from backend.domain.services.epcis_validation_service import EPCISValidationError
from backend.domain.services.retry_policy import (
    calculate_next_retry_time,
)
logger = logging.getLogger(__name__)

metadata = Base.metadata


# ==================================================
# 1. EPCIS INBOX TABLE
# ==================================================

epcis_inbox = Table(
    "epcis_inbox",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("idempotency_key", String(128), nullable=False, unique=True),
    Column("partner_id", String(128), nullable=False),
    Column("event_id", String(256), nullable=False),
    Column("event_version", String(32), nullable=False),
    Column("payload_hash", String(64), nullable=False),
    Column("raw_payload", LargeBinary, nullable=False),
    Column("source_metadata", Text, nullable=False),
    Column("status", String(32), nullable=False, default="RECEIVED"),
    Column("retry_count", Integer, nullable=False, default=0),
    Column("last_error", Text, nullable=True),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("next_retry_at", DateTime(timezone=True), nullable=True),
    Column("processing_started_at", DateTime(timezone=True), nullable=True),
    Column("lease_expires_at", DateTime(timezone=True), nullable=True),
    Column(
    "fencing_token",
    BigInteger,
    nullable=False,
    default=0,
    server_default="0",
    ),
    Index("ix_epcis_inbox_status", "status"),
    Index("ix_epcis_inbox_next_retry", "status", "next_retry_at"),
)


# ==================================================
# 2. DEAD LETTER QUEUE TABLE
# ==================================================

epcis_dlq = Table(
    "epcis_dlq",
    metadata,
    Column("dlq_id", String(64), primary_key=True),
    Column("idempotency_key", String(128), nullable=False),
    Column("partner_id", String(128), nullable=False),
    Column("event_id", String(256), nullable=False),
    Column("event_version", String(32), nullable=False),
    Column("payload_hash", String(64), nullable=False),
    Column("raw_payload", LargeBinary, nullable=False),
    Column("source_metadata", Text, nullable=False),
    Column("failure_reason", Text, nullable=False),
    Column("retry_count", Integer, nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("replayed_at", DateTime(timezone=True), nullable=True),
    Column("processing_started_at", DateTime(timezone=True), nullable=True),
    Column("lease_expires_at", DateTime(timezone=True), nullable=True),
    Column("next_retry_at", DateTime(timezone=True), nullable=True),
    Index("ix_epcis_dlq_status", "status"),
    Index("ix_epcis_dlq_next_retry", "status", "next_retry_at"),
)


# ==================================================
# 3. COMMON HELPERS
# ==================================================

def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def generate_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex}"


def make_idempotency_key(
    partner_id: str,
    event_id: str,
    event_version: str,
) -> str:
    raw_key = f"{partner_id}:{event_id}:{event_version}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def calculate_payload_hash(raw_payload: bytes) -> str:
    return hashlib.sha256(raw_payload).hexdigest()


def serialize_metadata(source_metadata: dict) -> str:
    return json.dumps(source_metadata, sort_keys=True, default=str)


def _processor_accepts_context(processor: Callable) -> bool:
    """Return True if processor accepts partner_id/event_version kwargs."""
    try:
        signature = inspect.signature(processor)
    except (TypeError, ValueError):
        return False

    parameters = signature.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return True

    return "partner_id" in parameters and "event_version" in parameters


def _invoke_processor(
    processor: Callable,
    raw_payload: bytes,
    partner_id: str,
    event_version: str,
) -> Any:
    """
    Invoke modern processors with identity context.

    Legacy one-argument processors remain callable for compatibility,
    but they cannot use the partner/version context. New replay processors
    should accept partner_id and event_version keyword arguments.
    """
    if _processor_accepts_context(processor):
        return processor(
            raw_payload,
            partner_id=partner_id,
            event_version=event_version,
        )

    logger.warning(
        "Legacy EPCIS processor %r does not accept partner_id/event_version; "
        "identity context is not passed to this callback",
        processor,
    )
    return processor(raw_payload)


# ==================================================
# 4. INITIALIZE RELIABILITY TABLES
# ==================================================

def initialize_reliability_tables() -> dict:
    metadata.create_all(
        bind=engine,
        tables=[epcis_inbox, epcis_dlq],
    )
    return {
        "status": "READY",
        "tables": ["epcis_inbox", "epcis_dlq"],
    }


# ==================================================
# 5. RECEIVE EPCIS EVENT
# ==================================================

def receive_event(
    partner_id: str,
    event_id: str,
    event_version: str,
    raw_payload: bytes,
    source_metadata: dict,
) -> dict:
    if not partner_id or not event_id or not event_version:
        raise ValueError("Partner ID, event ID and version are required")

    if not isinstance(raw_payload, bytes):
        raise TypeError("Original EPCIS payload must be bytes")

    if not isinstance(source_metadata, dict):
        raise TypeError("Source metadata must be a dictionary")

    idempotency_key = make_idempotency_key(
        partner_id, event_id, event_version
    )
    payload_hash = calculate_payload_hash(raw_payload)
    now = utc_now()

    event_data = {
        "id": generate_id("EPCIS"),
        "idempotency_key": idempotency_key,
        "partner_id": partner_id,
        "event_id": event_id,
        "event_version": event_version,
        "payload_hash": payload_hash,
        "raw_payload": raw_payload,
        "source_metadata": serialize_metadata(source_metadata),
        "status": "RECEIVED",
        "retry_count": 0,
        "last_error": None,
        "received_at": now,
        "updated_at": now,
        "next_retry_at": None,
        "processing_started_at": None,
        "lease_expires_at": None,
    }

    try:
        with engine.begin() as connection:
            inserted = connection.execute(
                insert(epcis_inbox)
                .values(**event_data)
                .on_conflict_do_nothing(
                    index_elements=["idempotency_key"]
                )
            )

            if inserted.rowcount == 1:
                return {
                    "status": "ACCEPTED",
                    "event_id": event_id,
                    "partner_id": partner_id,
                    "event_version": event_version,
                    "idempotency_key": idempotency_key,
                    "payload_hash": payload_hash,
                }

            existing = connection.execute(
                select(epcis_inbox).where(
                    epcis_inbox.c.idempotency_key == idempotency_key
                )
            ).mappings().one()

            if existing["payload_hash"] == payload_hash:
                return {
                    "status": "DUPLICATE",
                    "event_id": event_id,
                    "partner_id": partner_id,
                    "event_version": event_version,
                    "idempotency_key": idempotency_key,
                    "message": "Event already received",
                }

            conflict_reason = (
                "Same idempotency key received with a different payload hash"
            )

            connection.execute(
                update(epcis_inbox)
                .where(epcis_inbox.c.idempotency_key == idempotency_key)
                .values(
                    status="QUARANTINED",
                    last_error=conflict_reason,
                    updated_at=now,
                    next_retry_at=None,
                )
            )

            dlq_id = hashlib.sha256(
                f"{idempotency_key}:{payload_hash}".encode("utf-8")
            ).hexdigest()

            connection.execute(
                insert(epcis_dlq)
                .values(
                    dlq_id=dlq_id,
                    idempotency_key=idempotency_key,
                    partner_id=partner_id,
                    event_id=event_id,
                    event_version=event_version,
                    payload_hash=payload_hash,
                    raw_payload=raw_payload,
                    source_metadata=serialize_metadata(source_metadata),
                    failure_reason=conflict_reason,
                    retry_count=0,
                    status="QUARANTINED",
                    created_at=now,
                    replayed_at=None,
                    processing_started_at=None,
                    lease_expires_at=None,
                    next_retry_at=None,
                )
                .on_conflict_do_nothing(index_elements=["dlq_id"])
            )

            return {
                "status": "QUARANTINED",
                "event_id": event_id,
                "partner_id": partner_id,
                "event_version": event_version,
                "idempotency_key": idempotency_key,
                "reason": conflict_reason,
            }

    except SQLAlchemyError:
        logger.exception("Failed to receive EPCIS event %s", event_id)
        raise


# ==================================================
# 6. GET INBOX EVENT
# ==================================================

def get_inbox_event(idempotency_key: str):
    with engine.connect() as connection:
        row = connection.execute(
            select(epcis_inbox).where(
                epcis_inbox.c.idempotency_key == idempotency_key
            )
        ).mappings().one_or_none()
        return dict(row) if row else None


# ==================================================
# 7. MOVE EVENT TO DLQ
# ==================================================

def move_to_dlq(
    idempotency_key: str,
    failure_reason: str,
    retry_count: int,
) -> dict:
    with engine.begin() as connection:
        row = connection.execute(
            select(epcis_inbox).where(
                epcis_inbox.c.idempotency_key == idempotency_key
            )
        ).mappings().one_or_none()

        if row is None:
            raise ValueError("EPCIS inbox event not found")

        dlq_id = hashlib.sha256(
            f"{idempotency_key}:{row['payload_hash']}".encode("utf-8")
        ).hexdigest()
        now = utc_now()

        connection.execute(
            insert(epcis_dlq)
            .values(
                dlq_id=dlq_id,
                idempotency_key=idempotency_key,
                partner_id=row["partner_id"],
                event_id=row["event_id"],
                event_version=row["event_version"],
                payload_hash=row["payload_hash"],
                raw_payload=row["raw_payload"],
                source_metadata=row["source_metadata"],
                failure_reason=failure_reason,
                retry_count=retry_count,
                status="PENDING_REPLAY",
                created_at=now,
                replayed_at=None,
                processing_started_at=None,
                lease_expires_at=None,
                next_retry_at=None,
            )
            .on_conflict_do_nothing(index_elements=["dlq_id"])
        )

        connection.execute(
            update(epcis_inbox)
            .where(epcis_inbox.c.idempotency_key == idempotency_key)
            .values(
                status="DLQ",
                retry_count=retry_count,
                last_error=failure_reason,
                updated_at=now,
                next_retry_at=None,
                processing_started_at=None,
                lease_expires_at=None,
            )
        )

    return {
        "status": "DLQ",
        "idempotency_key": idempotency_key,
        "partner_id": row["partner_id"],
        "event_id": row["event_id"],
        "event_version": row["event_version"],
    }


# ==================================================
# 8. PROCESS EVENT WITH BOUNDED RETRY
# ==================================================


def process_event(
    idempotency_key: str,
    processor: Callable,
    max_retries: int = 3,
    fencing_token: int | None = None,
) -> dict:

    if max_retries < 1:
        raise ValueError("max_retries must be at least 1")

    # --------------------------------------------------
    # 1. LOAD EVENT AND VALIDATE WORKER OWNERSHIP
    # --------------------------------------------------

    with engine.begin() as connection:

        row = connection.execute(
            select(epcis_inbox).where(
                epcis_inbox.c.idempotency_key == idempotency_key
            )
        ).mappings().one_or_none()

        if row is None:
            raise ValueError("Event not found")

        if row["status"] == "COMPLETED":
            return {"status": "ALREADY_COMPLETED"}

        if row["status"] in {"QUARANTINED", "DLQ"}:
            return {
                "status": row["status"],
                "message": "Event requires controlled review",
            }

        # A worker-provided token must match the current
        # PROCESSING lease before execution can begin.
        if fencing_token is not None:
            if (
                row["status"] != "PROCESSING"
                or row["fencing_token"] != fencing_token
            ):
                return {
                    "status": "STALE_WORKER",
                    "message": "Worker no longer owns this event",
                }

        else:
            # Direct processing without a retry worker.
            connection.execute(
                update(epcis_inbox)
                .where(
                    epcis_inbox.c.idempotency_key == idempotency_key
                )
                .values(
                    status="PROCESSING",
                    processing_started_at=utc_now(),
                    updated_at=utc_now(),
                )
            )

        raw_payload = row["raw_payload"]
        retry_count = row["retry_count"]
        partner_id = row["partner_id"]
        event_version = row["event_version"]

    # --------------------------------------------------
    # 2. OWNERSHIP CONDITION FOR ALL FINAL DB UPDATES
    # --------------------------------------------------

    def ownership_conditions():
        conditions = [
            epcis_inbox.c.idempotency_key == idempotency_key,
            epcis_inbox.c.status == "PROCESSING",
        ]

        if fencing_token is not None:
            conditions.append(
                epcis_inbox.c.fencing_token == fencing_token
            )

        return conditions

    # --------------------------------------------------
    # 3. EXECUTE PROCESSOR
    # --------------------------------------------------

    try:

        _invoke_processor(
            processor,
            raw_payload,
            partner_id,
            event_version,
        )

        completed_at = utc_now()

        with engine.begin() as connection:

            result = connection.execute(
                update(epcis_inbox)
                .where(*ownership_conditions())
                .values(
                    status="COMPLETED",
                    updated_at=completed_at,
                    last_error=None,
                    next_retry_at=None,
                    retry_count=retry_count,
                    processing_started_at=None,
                    lease_expires_at=None,
                )
            )

            if result.rowcount != 1:
                return {
                    "status": "STALE_WORKER",
                    "message": "Completion rejected: worker ownership changed",
                }

        return {
            "status": "COMPLETED",
            "idempotency_key": idempotency_key,
            "partner_id": partner_id,
            "event_version": event_version,
        }
     # --------------------------------------------------
    # 4. PERMANENT EPCIS PAYLOAD CONFLICT
    # --------------------------------------------------

    except EPCISPayloadConflictError as exc:

        with engine.begin() as connection:

            result = connection.execute(
                update(epcis_inbox)
                .where(*ownership_conditions())
                .values(
                    status="QUARANTINED",
                    last_error=str(exc),
                    updated_at=utc_now(),
                    next_retry_at=None,
                    processing_started_at=None,
                    lease_expires_at=None,
                )
            )

            if result.rowcount != 1:
                return {
                    "status": "STALE_WORKER",
                    "message": "Conflict result rejected: worker ownership changed",
                }

        move_to_dlq(
            idempotency_key=idempotency_key,
            failure_reason=str(exc),
            retry_count=retry_count,
        )

        with engine.begin() as connection:

            connection.execute(
                update(epcis_inbox)
                .where(
                    epcis_inbox.c.idempotency_key == idempotency_key
                )
                .values(status="QUARANTINED")
            )

            connection.execute(
                update(epcis_dlq)
                .where(
                    epcis_dlq.c.idempotency_key == idempotency_key
                )
                .values(status="QUARANTINED")
            )

        return {
            "status": "QUARANTINED",
            "reason": "EPCIS_PAYLOAD_CONFLICT",
            "idempotency_key": idempotency_key,
            "partner_id": partner_id,
            "event_version": event_version,
            "error": str(exc),
            "retry_count": retry_count,
        }






    
    # --------------------------------------------------
    # 4. EPCIS VALIDATION FAILURE
    # --------------------------------------------------

    except EPCISValidationError as exc:

        with engine.begin() as connection:

            result = connection.execute(
                update(epcis_inbox)
                .where(*ownership_conditions())
                .values(
                    status="QUARANTINED",
                    last_error=str(exc),
                    updated_at=utc_now(),
                    next_retry_at=None,
                    processing_started_at=None,
                    lease_expires_at=None,
                )
            )

            if result.rowcount != 1:
                return {
                    "status": "STALE_WORKER",
                    "message": "Validation result rejected: worker ownership changed",
                }

        # The event is now in a non-retryable state.
        move_to_dlq(
            idempotency_key=idempotency_key,
            failure_reason=str(exc),
            retry_count=retry_count,
        )

        with engine.begin() as connection:

            connection.execute(
                update(epcis_inbox)
                .where(
                    epcis_inbox.c.idempotency_key == idempotency_key
                )
                .values(status="QUARANTINED")
            )

            connection.execute(
                update(epcis_dlq)
                .where(
                    epcis_dlq.c.idempotency_key == idempotency_key
                )
                .values(status="QUARANTINED")
            )

        return {
            "status": "QUARANTINED",
            "idempotency_key": idempotency_key,
            "partner_id": partner_id,
            "event_version": event_version,
            "reason": str(exc),
            "validation_errors": getattr(exc, "errors", []),
            "retry_count": retry_count,
        }

    # --------------------------------------------------
    # 5. GENERAL PROCESSING FAILURE
    # --------------------------------------------------

    except Exception as exc:

        next_retry = retry_count + 1
        failed_at = utc_now()

        # ----------------------------------------------
        # MAXIMUM RETRIES REACHED
        # ----------------------------------------------

        if next_retry >= max_retries:

            with engine.begin() as connection:

                result = connection.execute(
                    update(epcis_inbox)
                    .where(*ownership_conditions())
                    .values(
                        status="DLQ_PENDING",
                        retry_count=next_retry,
                        last_error=str(exc),
                        updated_at=failed_at,
                        next_retry_at=None,
                        processing_started_at=None,
                        lease_expires_at=None,
                    )
                )

                if result.rowcount != 1:
                    return {
                        "status": "STALE_WORKER",
                        "message": "DLQ transition rejected: worker ownership changed",
                    }

            move_to_dlq(
                idempotency_key=idempotency_key,
                failure_reason=str(exc),
                retry_count=next_retry,
            )

            return {
                "status": "DLQ",
                "retry_count": next_retry,
                "partner_id": partner_id,
                "event_version": event_version,
                "error": str(exc),
            }

        # ----------------------------------------------
        # SCHEDULE NEXT RETRY
        # ----------------------------------------------

        retry_at = calculate_next_retry_time(next_retry)

        with engine.begin() as connection:

            result = connection.execute(
                update(epcis_inbox)
                .where(*ownership_conditions())
                .values(
                    status="RETRY_PENDING",
                    retry_count=next_retry,
                    last_error=str(exc),
                    updated_at=failed_at,
                    next_retry_at=retry_at,
                    processing_started_at=None,
                    lease_expires_at=None,
                )
            )

            if result.rowcount != 1:
                return {
                    "status": "STALE_WORKER",
                    "message": "Retry scheduling rejected: worker ownership changed",
                }

        return {
            "status": "RETRY_PENDING",
            "retry_count": next_retry,
            "next_retry_at": retry_at,
            "partner_id": partner_id,
            "event_version": event_version,
            "error": str(exc),
        }

# ==================================================
# 9. GET DLQ EVENTS
# ==================================================

def get_dlq_events():
    with engine.connect() as connection:
        rows = connection.execute(
            select(
                epcis_dlq.c.dlq_id,
                epcis_dlq.c.idempotency_key,
                epcis_dlq.c.event_id,
                epcis_dlq.c.partner_id,
                epcis_dlq.c.event_version,
                epcis_dlq.c.failure_reason,
                epcis_dlq.c.retry_count,
                epcis_dlq.c.status,
                epcis_dlq.c.created_at,
                epcis_dlq.c.replayed_at,
                epcis_dlq.c.next_retry_at,
            ).order_by(epcis_dlq.c.created_at.desc())
        ).mappings().all()

        return [dict(row) for row in rows]


# ==================================================
# 10. REPLAY DLQ EVENT
# ==================================================

def replay_dlq_event(
    dlq_id: str,
    processor: Callable,
) -> dict:
    now = utc_now()

    # Atomically claim only replayable records.
    with engine.begin() as connection:
        row = connection.execute(
            select(epcis_dlq)
            .where(epcis_dlq.c.dlq_id == dlq_id)
            .with_for_update()
        ).mappings().one_or_none()

        if row is None:
            raise ValueError("DLQ event not found")

        if row["status"] == "REPLAYED":
            return {"status": "ALREADY_REPLAYED"}

        if row["status"] == "REPLAYING":
            return {"status": "REPLAY_IN_PROGRESS"}

        if row["status"] == "QUARANTINED":
            return {
                "status": "QUARANTINED",
                "message": "Event requires authorized review before replay",
            }

        if row["status"] not in {"PENDING_REPLAY", "RETRY_PENDING"}:
            return {
                "status": row["status"],
                "message": "DLQ record is not eligible for replay",
            }

        connection.execute(
            update(epcis_dlq)
            .where(epcis_dlq.c.dlq_id == dlq_id)
            .values(
                status="REPLAYING",
                processing_started_at=now,
            )
        )

        raw_payload = row["raw_payload"]
        key = row["idempotency_key"]
        partner_id = row["partner_id"]
        event_version = row["event_version"]

    try:
        _invoke_processor(
            processor,
            raw_payload,
            partner_id,
            event_version,
        )

        completed_at = utc_now()
        with engine.begin() as connection:
            connection.execute(
                update(epcis_dlq)
                .where(epcis_dlq.c.dlq_id == dlq_id)
                .values(
                    status="REPLAYED",
                    replayed_at=completed_at,
                    processing_started_at=None,
                    lease_expires_at=None,
                    next_retry_at=None,
                )
            )

            connection.execute(
                update(epcis_inbox)
                .where(epcis_inbox.c.idempotency_key == key)
                .values(
                    status="COMPLETED",
                    last_error=None,
                    updated_at=completed_at,
                    next_retry_at=None,
                    processing_started_at=None,
                    lease_expires_at=None,
                )
            )

        return {
            "status": "REPLAYED",
            "dlq_id": dlq_id,
            "idempotency_key": key,
            "partner_id": partner_id,
            "event_version": event_version,
        }

    except Exception as exc:
        failed_at = utc_now()
        with engine.begin() as connection:
            connection.execute(
                update(epcis_dlq)
                .where(epcis_dlq.c.dlq_id == dlq_id)
                .values(
                    status="PENDING_REPLAY",
                    failure_reason=str(exc),
                    processing_started_at=None,
                    lease_expires_at=None,
                    next_retry_at=None,
                )
            )
            connection.execute(
                update(epcis_inbox)
                .where(epcis_inbox.c.idempotency_key == key)
                .values(
                    status="RETRY_PENDING",
                    last_error=str(exc),
                    updated_at=failed_at,
                    processing_started_at=None,
                    lease_expires_at=None,
                )
            )
        raise


# ==================================================
# 11. QUARANTINE QUERY HELPERS
# ==================================================

def get_quarantined_events():
    """
    Return a summary of events requiring manual review.
    Raw payload bytes are intentionally not returned.
    """
    with engine.connect() as connection:
        rows = connection.execute(
            select(
                epcis_dlq.c.dlq_id,
                epcis_dlq.c.partner_id,
                epcis_dlq.c.event_id,
                epcis_dlq.c.event_version,
                epcis_dlq.c.payload_hash,
                epcis_dlq.c.failure_reason,
                epcis_dlq.c.retry_count,
                epcis_dlq.c.status,
                epcis_dlq.c.created_at,
            )
            .where(epcis_dlq.c.status == "QUARANTINED")
            .order_by(epcis_dlq.c.created_at.desc())
        ).mappings().all()

        return [dict(row) for row in rows]


def get_quarantined_event_details(dlq_id: str):
    """
    Return review details for one quarantined event.
    Raw payload bytes are intentionally not exposed.
    """
    with engine.connect() as connection:
        row = connection.execute(
            select(
                epcis_dlq.c.dlq_id,
                epcis_dlq.c.partner_id,
                epcis_dlq.c.event_id,
                epcis_dlq.c.event_version,
                epcis_dlq.c.payload_hash,
                epcis_dlq.c.source_metadata,
                epcis_dlq.c.failure_reason,
                epcis_dlq.c.retry_count,
                epcis_dlq.c.status,
                epcis_dlq.c.created_at,
            ).where(
                epcis_dlq.c.dlq_id == dlq_id,
                epcis_dlq.c.status == "QUARANTINED",
            )
        ).mappings().one_or_none()

    if row is None:
        return None

    result = dict(row)
    try:
        result["source_metadata"] = json.loads(result["source_metadata"])
    except (TypeError, json.JSONDecodeError):
        result["source_metadata"] = {}

    return result
