
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.models import EPCISEvent

from backend.domain.services.epc_identifier_service import (
    extract_epc_list,
)

from backend.agents.traceability_agent import (
    reconstruct_trace,
)

from backend.domain.services.trace_sequence_validator import (
    validate_trace_sequence,
)


def _get_location(raw_payload: dict) -> str:
    """
    Extract location from EPCIS payload.
    Prefer bizLocation, otherwise readPoint.
    """

    if not isinstance(raw_payload, dict):
        return "UNKNOWN"

    biz_location = raw_payload.get("bizLocation") or {}
    read_point = raw_payload.get("readPoint") or {}

    location_id = None

    if isinstance(biz_location, dict):
        location_id = biz_location.get("id")

    if not location_id and isinstance(read_point, dict):
        location_id = read_point.get("id")

    return location_id or "UNKNOWN"


def _to_utc_iso(value) -> str:
    """
    Convert string or datetime timestamp to UTC ISO format.
    """

    if value is None:
        raise ValueError("EPCIS event timestamp is missing")

    if isinstance(value, str):
        value = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

    if not isinstance(value, datetime):
        raise ValueError("Invalid EPCIS event timestamp")

    if value.tzinfo is None:
        # Assumption: naive DB timestamps were stored in UTC.
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc).isoformat()


def get_serial_trace_events(
    db: Session,
    gtin: str,
    serial_number: str,
) -> list:
    """
    Retrieve EPCIS events matching a GTIN + serial number.

    Events are converted into the format expected
    by the Traceability Agent.
    """

    statement = select(EPCISEvent).order_by(
        EPCISEvent.event_time.asc(),
        EPCISEvent.event_id.asc(),
    )

    rows = db.scalars(statement).all()

    trace_events = []

    for row in rows:

        normalized = row.normalized_data or {}

        if not isinstance(normalized, dict):
            normalized = {}

        raw_payload = normalized.get("raw_payload") or {}

        if not isinstance(raw_payload, dict):
            raw_payload = {}

        # Prefer normalized EPC list.
        # Fall back to the original EPCIS payload.
        epc_list = normalized.get("epc_list")

        if epc_list is None:
            epc_list = raw_payload.get("epcList", [])

        try:
            extracted = extract_epc_list(epc_list)

        except (ValueError, TypeError):
            continue

        matching_identifier = any(
            item.get("gtin") == gtin
            and item.get("serial_number") == serial_number
            for item in extracted["identifiers"]
        )

        if not matching_identifier:
            continue

        # Prefer normalized timestamp.
        # Fall back to the database event_time.
        event_time = normalized.get("event_time_utc")

        try:
            if event_time is None:
                event_time = _to_utc_iso(row.event_time)
            else:
                event_time = _to_utc_iso(event_time)

        except (ValueError, TypeError):
            continue

        trace_events.append({
            "event_id": row.event_id,
            "event_time_utc": event_time,
            "biz_step": (
                normalized.get("biz_step")
                or row.biz_step
                or "UNKNOWN"
            ),
            "location": _get_location(raw_payload),
            "partner_id": row.partner_id,
            "epc_list": [serial_number],
        })

    return trace_events


def run_database_traceability(
    db: Session,
    identity_result: dict,
) -> dict:
    """
    Execute database-backed traceability
    only after successful product identity resolution.
    """

    if not isinstance(identity_result, dict):
        return {
            "agent": "A03_TRACEABILITY",
            "status": "INVALID_IDENTITY_RESULT",
            "message": "Identity result must be a dictionary",
        }

    if identity_result.get("status") != "IDENTITY_RESOLVED":
        return {
            "agent": "A03_TRACEABILITY",
            "status": "IDENTITY_NOT_RESOLVED",
            "message": (
                "Traceability skipped because identity "
                "is not resolved"
            ),
            "identity_result": identity_result,
        }

    gtin = identity_result.get("gtin")
    serial_number = identity_result.get("serial_number")

    if not gtin or not serial_number:
        raise ValueError(
            "Identity result must contain GTIN and serial_number"
        )

    events = get_serial_trace_events(
        db=db,
        gtin=gtin,
        serial_number=serial_number,
    )

    sequence_result = validate_trace_sequence(events)

    trace_result = reconstruct_trace(
        serial_number=serial_number,
        events=events,
    )

    return {
        "agent": "A03_TRACEABILITY",
        "gtin": gtin,
        "serial_number": serial_number,
        "events_found": len(events),
        "traceability_result": trace_result,
        "sequence_validation": sequence_result,
    }
