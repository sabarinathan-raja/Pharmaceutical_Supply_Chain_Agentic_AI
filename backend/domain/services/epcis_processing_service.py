"""
Unified EPCIS Processing Service.

Responsibilities:
- Validate incoming EPCIS JSON before persistence.
- Route single events and eventList batches to their consumers.
- Preserve partner_id and event_version from inbox/DLQ processing.
- Build a callback compatible with EPCIS reliability retry and replay.
"""

import logging
from typing import Any

from backend.domain.services.epcis_validation_service import (
    validate_epcis_payload,
)

from backend.domain.services.epcis_consumer import (
    epcis_consumer,
)

from backend.domain.services.epcis_batch_consumer import (
    consume_epcis_batch,
)

logger = logging.getLogger(__name__)


# ==================================================
# PARTNER RESOLUTION
# ==================================================

def _get_registered_partner_id(
    partner_id: str | None,
) -> str | None:
    """
    Resolve partner ID against the TradingPartner master table.

    EPCISEvent.partner_id references trading_partners.
    """

    if not partner_id:
        return None

    from backend.database.connection import SessionLocal
    from backend.database.models import TradingPartner

    db = SessionLocal()

    try:
        partner = db.get(
            TradingPartner,
            partner_id
        )

        return partner.partner_id if partner else None

    finally:
        db.close()


# ==================================================
# UNIFIED EPCIS PROCESSOR
# ==================================================

def process_epcis_payload(
    raw_payload: bytes,
    partner_id: str | None = None,
    event_version: str = "2.0",
    correction_context: dict | None = None,
) -> dict[str, Any]:

    if not isinstance(raw_payload, bytes) or not raw_payload:
        raise ValueError(
            "EPCIS payload must be non-empty bytes"
        )

    if not event_version:
        raise ValueError(
            "EPCIS event version is required"
        )

    # ----------------------------------------------
    # STEP 1: VALIDATION
    # ----------------------------------------------

    validation_result = validate_epcis_payload(
        raw_payload
    )

    processing_type = validation_result[
        "processing_type"
    ]

    # ----------------------------------------------
    # STEP 2: PARTNER RESOLUTION
    # ----------------------------------------------

    registered_partner_id = _get_registered_partner_id(
        partner_id
    )

    # ----------------------------------------------
    # STEP 3: ROUTE TO CONSUMER
    # ----------------------------------------------

    if correction_context is not None and processing_type == "EPCIS_BATCH":
        raise ValueError("Correction replay supports exactly one EPCIS event")

    if processing_type == "EPCIS_BATCH":

        result = consume_epcis_batch(
            raw_payload=raw_payload,
            partner_id=registered_partner_id,
            event_version=event_version,
        )

    else:

        effective_correction_context = None
        if correction_context is not None:
            effective_correction_context = dict(correction_context)
            effective_correction_context["resolved_partner_id"] = registered_partner_id

        result = epcis_consumer.consume_and_persist(
            raw_payload=raw_payload,
            partner_id=registered_partner_id,
            event_version=event_version,
            correction_context=effective_correction_context,
        )

    # ----------------------------------------------
    # STEP 4: RETURN RESULT
    # ----------------------------------------------

    return {
        "status": "SUCCESS",
        "processing_type": processing_type,
        "partner_id": partner_id,
        "event_version": event_version,
        "validation": validation_result,
        "result": result,
    }


# ==================================================
# BUILD RELIABILITY PROCESSOR
# ==================================================

def build_epcis_processor(
    partner_id: str | None = None,
    event_version: str = "2.0",
):
    """
    Build processor callback for reliability service.

    Supports:
        processor(raw_payload)

    Also supports:
        processor(
            raw_payload,
            partner_id=...,
            event_version=...
        )
    """

    processor_partner_id = partner_id
    processor_event_version = event_version

    def processor(
        raw_payload: bytes,
        partner_id: str | None = None,
        event_version: str | None = None,
    ) -> dict[str, Any]:

        effective_partner_id = (
            partner_id
            if partner_id is not None
            else processor_partner_id
        )

        effective_event_version = (
            event_version or processor_event_version
        )

        try:

            return process_epcis_payload(
                raw_payload=raw_payload,
                partner_id=effective_partner_id,
                event_version=effective_event_version,
            )

        except Exception:

            logger.exception(
                "EPCIS payload processing failed "
                "(partner_id=%s, event_version=%s)",
                effective_partner_id,
                effective_event_version,
            )

            raise

    return processor