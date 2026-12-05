
import json
from datetime import datetime
from typing import Any


SUPPORTED_EVENT_TYPES = {
    "ObjectEvent",
    "AggregationEvent",
    "TransactionEvent",
    "TransformationEvent",
}


class EPCISValidationError(Exception):
    """Raised when an EPCIS payload fails permanent validation."""

    permanent = True

    def __init__(self, errors: list[str]):
        self.errors = errors
        message = "; ".join(errors)
        super().__init__(message)


def _parse_datetime(value: Any) -> bool:
    """Check that an ISO-8601 timestamp includes a timezone."""

    if not isinstance(value, str) or not value.strip():
        return False

    try:
        normalized = value.strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)

        return (
            parsed.tzinfo is not None
            and parsed.utcoffset() is not None
        )
    except (ValueError, TypeError):
        return False


def validate_epcis_event(event: Any) -> dict:
    """Validate the basic structure of one EPCIS event."""

    errors = []

    if not isinstance(event, dict):
        raise EPCISValidationError([
            "Each EPCIS event must be a JSON object"
        ])

    event_id = event.get("eventID") or event.get("id")

    if not isinstance(event_id, str) or not event_id.strip():
        errors.append("eventID is required and must be a non-empty string")

    event_type = event.get("type") or event.get("eventType")

    # Some EPCIS JSON-LD payloads represent type as a list.
    if isinstance(event_type, list):
        event_type = next(
            (
                item for item in event_type
                if isinstance(item, str)
                and item.rsplit("/", 1)[-1] in SUPPORTED_EVENT_TYPES
            ),
            None
        )

    if isinstance(event_type, str):
        event_type = event_type.rsplit("/", 1)[-1]

    if event_type not in SUPPORTED_EVENT_TYPES:
        errors.append(
            "Unsupported or missing EPCIS event type. "
            f"Supported types: {', '.join(sorted(SUPPORTED_EVENT_TYPES))}"
        )

    event_time = event.get("eventTime")

    if not _parse_datetime(event_time):
        errors.append(
            "eventTime must be a valid ISO-8601 timestamp with timezone"
        )

    if errors:
        raise EPCISValidationError(errors)

    return {
        "valid": True,
        "event_id": event_id,
        "event_type": event_type,
    }


def validate_epcis_payload(raw_payload: bytes | dict) -> dict:
    """Validate a single EPCIS event or an EPCIS eventList batch."""

    if isinstance(raw_payload, bytes):
        try:
            payload = json.loads(raw_payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EPCISValidationError([
                "Payload must contain valid UTF-8 encoded JSON"
            ]) from exc

    elif isinstance(raw_payload, dict):
        payload = raw_payload

    else:
        raise EPCISValidationError([
            "Payload must be bytes or a JSON object"
        ])

    if isinstance(payload, list):
        events = payload
        payload_type = "EPCIS_BATCH"

    elif isinstance(payload, dict):
        epcis_body = payload.get("epcisBody")

        if isinstance(epcis_body, dict) and "eventList" in epcis_body:
            events = epcis_body.get("eventList")
            payload_type = "EPCIS_BATCH"
        elif "eventList" in payload:
            events = payload.get("eventList")
            payload_type = "EPCIS_BATCH"
        else:
            events = [payload]
            payload_type = "EPCIS_SINGLE"

    else:
        raise EPCISValidationError([
            "EPCIS payload must be a JSON object or event list"
        ])

    if not isinstance(events, list) or not events:
        raise EPCISValidationError([
            "EPCIS eventList must be a non-empty list"
        ])

    validated_events = []
    seen_event_ids = set()
    errors = []

    for index, event in enumerate(events):
        try:
            result = validate_epcis_event(event)

            event_id = result["event_id"]

            if event_id in seen_event_ids:
                errors.append(
                    f"Event at index {index}: duplicate eventID '{event_id}'"
                )
            else:
                seen_event_ids.add(event_id)
                validated_events.append(result)

        except EPCISValidationError as exc:
            for error in exc.errors:
                errors.append(f"Event at index {index}: {error}")

    if errors:
        raise EPCISValidationError(errors)

    return {
        "valid": True,
        "processing_type": payload_type,
        "event_count": len(validated_events),
        "events": validated_events,
    }
