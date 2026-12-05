
import hashlib
import json

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from backend.database.connection import SessionLocal
from backend.repositories.pharma_repository import (
    EPCISEventRepository
)

from backend.integrations.epcis.normalizer import (
    normalize_epcis_payload
)


# ==================================================
# HELPERS
# ==================================================

def parse_utc_timestamp(value: str) -> datetime:

    parsed = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if parsed.tzinfo is None:
        raise ValueError(
            "Normalized event timestamp has no timezone"
        )

    return parsed.astimezone(timezone.utc)


def calculate_hash(raw_payload: bytes) -> str:

    return hashlib.sha256(
        raw_payload
    ).hexdigest()


def calculate_event_hash(event: dict) -> str:
    """
    Calculate a stable hash using the original EPCIS event.

    Generated normalization timestamps must not change
    the hash when the same event is retried.
    """

    if not isinstance(event, dict):
        raise TypeError("Event must be a dictionary")

    source_event = event.get("source_event")

    # Prefer the original EPCIS event.
    # This avoids hashing generated record_time_utc values.
    if isinstance(source_event, dict):
        hash_input = source_event
    else:
        hash_input = event.copy()

        # Fallback for normalized events without source_event.
        if hash_input.get("record_time_original") is None:
            hash_input.pop("record_time_utc", None)

    canonical_event = json.dumps(
        hash_input,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")

    return calculate_hash(canonical_event)




# ==================================================
# EPCIS CONSUMER
# ==================================================

class EPCISConsumer:

    def __init__(self):

        self.consumer_name = "EPCIS_CONSUMER"

    # ==============================================
    # CONSUME AND PERSIST
    # ==============================================

    def consume_and_persist(
        self,
        raw_payload: bytes,
        partner_id: str | None = None,
        db: Session | None = None,
        event_version: str = "2.0",
        correction_context: dict | None = None,
    ) -> dict[str, Any]:

        if not raw_payload:
            raise ValueError(
                "Empty EPCIS payload"
            )

        if not event_version:
            raise ValueError(
                "EPCIS event version is required"
            )

        # Normalize incoming EPCIS payload.
        normalized_result = normalize_epcis_payload(
            raw_payload
        )

        normalized_events = normalized_result["events"]

        if not normalized_events:
            raise ValueError(
                "No events available for processing"
            )

        # Use provided session or create our own.
        own_session = db is None

        session = db or SessionLocal()

        created_events = []
        duplicate_events = []
        corrected_events = []

        if correction_context is not None and len(normalized_events) != 1:
            raise ValueError("Correction replay must contain exactly one EPCIS event")

        try:

            for event in normalized_events:

                # Allow event-level version override.
                current_event_version = str(
                    event.get(
                        "event_version",
                        event_version
                    )
                )

                # Calculate hash for this individual event.
                event_payload_hash = calculate_event_hash(
                    event
                )

                event_data = {

                    "event_id": event["event_id"],

                    "event_type": event["event_type"],

                    "event_time": parse_utc_timestamp(
                        event["event_time_utc"]
                    ),

                    "record_time": datetime.now(
                        timezone.utc
                    ),

                    "biz_step": event.get("biz_step"),

                    "payload_hash": event_payload_hash,

                    # Partner-scoped identity.
                    "partner_id": partner_id,

                    # Event version for idempotency.
                    "event_version": current_event_version,

                    # Raw bytes remain preserved in
                    # the EPCIS inbox for this MVP.
                    "raw_payload_ref": None,

                    "normalized_data": event,

                    "processing_status": "NORMALIZED"
                }

                if correction_context is not None:
                    if (
                        event["event_id"] != correction_context.get("event_id")
                        or current_event_version != correction_context.get("event_version")
                    ):
                        raise ValueError(
                            "Normalized EPCIS identity does not match correction authorization"
                        )

                    authorized_context = dict(correction_context)
                    authorized_context["normalized_event_hash"] = event_payload_hash

                    stored_event, created = EPCISEventRepository.apply_correction(
                        session,
                        event_data,
                        authorized_context,
                    )
                    corrected_events.append(stored_event.event_id)

                else:
                    stored_event, created = EPCISEventRepository.create(
                        session,
                        event_data
                    )

                    if created:
                        created_events.append(stored_event.event_id)
                    else:
                        duplicate_events.append(stored_event.event_id)

            # Commit all events as one transaction.
            session.commit()

            return {

                "consumer": self.consumer_name,

                "status": "SUCCESS",

                "total_events": len(normalized_events),

                "created_count": len(created_events),

                "duplicate_count": len(duplicate_events),

                "corrected_count": len(corrected_events),

                "created_event_ids": created_events,

                "duplicate_event_ids": duplicate_events,

                "corrected_event_ids": corrected_events

            }

        except Exception:

            session.rollback()
            raise

        finally:

            if own_session:
                session.close()


# ==================================================
# SHARED CONSUMER INSTANCE
# ==================================================

epcis_consumer = EPCISConsumer()


# ==================================================
# REPLAY COMPATIBLE PROCESSOR
# ==================================================

def consume_epcis_payload(
    raw_payload: bytes
) -> dict[str, Any]:

    return epcis_consumer.consume_and_persist(
        raw_payload=raw_payload,
        partner_id=None,
        event_version="2.0"
    )
