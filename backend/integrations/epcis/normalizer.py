
import json

from datetime import datetime, timezone
from typing import Any


# ==================================================
# SUPPORTED EPCIS EVENT TYPES
# ==================================================

SUPPORTED_EVENT_TYPES = {
    "ObjectEvent",
    "AggregationEvent",
    "TransactionEvent",
    "TransformationEvent"
}


# ==================================================
# COMMON HELPERS
# ==================================================

def parse_timestamp(value: str) -> datetime:

    if not isinstance(value, str) or not value.strip():

        raise ValueError(
            "Event timestamp is required"
        )

    try:

        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

    except ValueError as exc:

        raise ValueError(
            "Invalid EPCIS timestamp"
        ) from exc

    if parsed.tzinfo is None:

        raise ValueError(
            "Timestamp must contain timezone information"
        )

    return parsed


def to_utc(value: datetime) -> datetime:

    return value.astimezone(timezone.utc)


def get_event_type(event: dict) -> str:

    event_type = event.get("type")

    if not event_type:
        event_type = event.get("eventType")

    if not event_type:
        raise ValueError("EPCIS event type is missing")

    if event_type not in SUPPORTED_EVENT_TYPES:

        raise ValueError(
            f"Unsupported EPCIS event type: {event_type}"
        )

    return event_type


# ==================================================
# NORMALIZE ONE EPCIS EVENT
# ==================================================

def normalize_epcis_event(
    event: dict[str, Any]
) -> dict[str, Any]:

    if not isinstance(event, dict):

        raise ValueError(
            "EPCIS event must be a JSON object"
        )

    # ----------------------------------------------
    # 1. Event identity
    # ----------------------------------------------

    event_id = (
        event.get("eventID")
        or event.get("id")
    )

    if not event_id:

        raise ValueError(
            "EPCIS event ID is missing"
        )

    # ----------------------------------------------
    # 2. Event type
    # ----------------------------------------------

    event_type = get_event_type(event)

    # ----------------------------------------------
    # 3. Event timestamp
    # ----------------------------------------------

    event_time = parse_timestamp(
        event.get("eventTime")
    )

    # Preserve original timestamp and timezone.
    original_event_time = event["eventTime"]

    normalized_event_time = to_utc(
        event_time
    )

    # ----------------------------------------------
    # 4. Record timestamp
    # ----------------------------------------------

    record_time_value = event.get(
        "recordTime"
    )

    if record_time_value:

        record_time = parse_timestamp(
            record_time_value
        )

    else:

        record_time = datetime.now(
            timezone.utc
        )

    # ----------------------------------------------
    # 5. Business step and disposition
    # ----------------------------------------------

    business_step = event.get(
        "bizStep"
    )

    disposition = event.get(
        "disposition"
    )

    # ----------------------------------------------
    # 6. EPC identifiers
    # ----------------------------------------------

    epc_list = event.get(
        "epcList",
        []
    )

    if epc_list is None:
        epc_list = []

    if not isinstance(epc_list, list):

        raise ValueError(
            "epcList must be a list"
        )

    # ----------------------------------------------
    # 7. Location information
    # ----------------------------------------------

    read_point = event.get(
        "readPoint",
        {}
    )

    business_location = event.get(
        "bizLocation",
        {}
    )

    if not isinstance(read_point, dict):

        raise ValueError(
            "readPoint must be an object"
        )

    if not isinstance(business_location, dict):

        raise ValueError(
            "bizLocation must be an object"
        )

    # ----------------------------------------------
    # 8. Build normalized event
    # ----------------------------------------------

    normalized = {

        "event_id": event_id,

        "event_type": event_type,

        "event_time_original": original_event_time,

        "event_time_utc": normalized_event_time.isoformat(),

        "event_timezone_offset": event.get(
            "eventTimeZoneOffset"
        ),

        "record_time_original": record_time_value,

        "record_time_utc": to_utc(
            record_time
        ).isoformat(),

        "biz_step": business_step,

        "disposition": disposition,

        "epc_list": epc_list,

        "read_point": read_point,

        "biz_location": business_location,

        "action": event.get("action"),

        "source_event": event
    }

    return normalized


# ==================================================
# NORMALIZE EPCIS JSON PAYLOAD
# ==================================================

def normalize_epcis_payload(
    raw_payload: bytes
) -> dict[str, Any]:

    if not isinstance(raw_payload, bytes):

        raise TypeError(
            "EPCIS payload must be bytes"
        )

    try:

        payload = json.loads(
            raw_payload
        )

    except (
        json.JSONDecodeError,
        UnicodeDecodeError
    ) as exc:

        raise ValueError(
            "Invalid EPCIS JSON payload"
        ) from exc

    # ----------------------------------------------
    # Single event
    # ----------------------------------------------

    if isinstance(payload, dict):

        if "eventList" in payload:

            event_list = payload["eventList"]

            if not isinstance(event_list, list):

                raise ValueError(
                    "eventList must be a list"
                )

            return {
                "event_count": len(event_list),

                "events": [
                    normalize_epcis_event(event)
                    for event in event_list
                ]
            }

        return {
            "event_count": 1,

            "events": [
                normalize_epcis_event(payload)
            ]
        }

    # ----------------------------------------------
    # Event list
    # ----------------------------------------------

    if isinstance(payload, list):

        return {
            "event_count": len(payload),

            "events": [
                normalize_epcis_event(event)
                for event in payload
            ]
        }

    raise ValueError(
        "Unsupported EPCIS payload structure"
    )
