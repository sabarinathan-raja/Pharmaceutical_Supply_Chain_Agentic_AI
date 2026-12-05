
"""
EPCIS Batch Ingestion Service

Responsibilities:
1. Parse EPCIS batch payload.
2. Validate eventList.
3. Detect duplicate event IDs inside a batch.
4. Generate a deterministic batch ID.
5. Preserve the original payload bytes.
"""

import hashlib
import json


def validate_batch_payload(payload: dict) -> list:
    """
    Extract eventList and validate event IDs.
    """

    if not isinstance(payload, dict):
        raise ValueError(
            "EPCIS payload must be a JSON object"
        )

    epcis_body = payload.get("epcisBody")

    if not isinstance(epcis_body, dict):
        raise ValueError(
            "EPCIS document must contain epcisBody"
        )

    events = epcis_body.get("eventList")

    if not isinstance(events, list) or not events:
        raise ValueError(
            "EPCIS eventList must contain at least one event"
        )

    seen_event_ids = set()

    for index, event in enumerate(events):

        if not isinstance(event, dict):
            raise ValueError(
                f"Invalid event object at index {index}"
            )

        event_id = (
            event.get("eventID")
            or event.get("id")
        )

        if not event_id:
            raise ValueError(
                f"Event ID missing at index {index}"
            )

        if not isinstance(event_id, str):
            raise ValueError(
                f"Event ID must be a string at index {index}"
            )

        event_id = event_id.strip()

        if not event_id:
            raise ValueError(
                f"Event ID cannot be empty at index {index}"
            )

        if event_id in seen_event_ids:
            raise ValueError(
                f"Duplicate event ID found in batch: {event_id}"
            )

        seen_event_ids.add(event_id)

    return events


def create_batch_id(
    events: list,
    event_version: str = "2.0",
) -> str:
    """
    Create a deterministic batch ID from event IDs.

    The same set of event IDs and version produces
    the same batch ID regardless of event ordering.
    """

    event_ids = sorted(
        (
            event.get("eventID")
            or event.get("id")
        )
        for event in events
    )

    identity = {
        "event_version": event_version,
        "event_ids": event_ids,
    }

    canonical_identity = json.dumps(
        identity,
        sort_keys=True,
        separators=(",", ":"),
    )

    digest = hashlib.sha256(
        canonical_identity.encode("utf-8")
    ).hexdigest()

    return f"BATCH-{digest}"


def prepare_batch(
    raw_payload: bytes,
    event_version: str = "2.0",
):
    """
    Parse and prepare the original EPCIS batch.

    Original bytes are retained for inbox storage.
    """

    if not isinstance(raw_payload, bytes):
        raise TypeError(
            "raw_payload must be bytes"
        )

    if not raw_payload:
        raise ValueError(
            "EPCIS batch payload is empty"
        )

    try:
        payload = json.loads(raw_payload)

    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(
            "Invalid EPCIS batch JSON"
        ) from exc

    events = validate_batch_payload(payload)

    batch_id = create_batch_id(
        events=events,
        event_version=event_version,
    )

    return {
        "batch_id": batch_id,
        "event_count": len(events),
        "events": events,
        "raw_payload": raw_payload,
        "event_version": event_version,
    }
