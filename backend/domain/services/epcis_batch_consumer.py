
"""
EPCIS Batch Consumer

Processes each event independently.

Successful events are persisted immediately.
Failed events are reported so the reliability
service can retry the original batch.

Partner-scoped idempotency is handled by
EPCISEventRepository using:

partner_id + event_id + event_version
"""

import json
import logging
from backend.domain.exceptions import EPCISPayloadConflictError
from backend.domain.services.epcis_consumer import (
    epcis_consumer,
)

logger = logging.getLogger(__name__)


class EPCISBatchProcessingError(Exception):
    """Raised when one or more batch events fail."""

    def __init__(self, result: dict):
        self.result = result

        super().__init__(
            f"Batch processing failed: "
            f"{result['failed_events']} event(s) failed"
        )


def consume_epcis_batch(
    raw_payload: bytes,
    partner_id: str | None = None,
    event_version: str = "2.0",
):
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

    if not isinstance(payload, dict):
        raise ValueError(
            "EPCIS batch must be a JSON object"
        )

    epcis_body = payload.get("epcisBody")

    if not isinstance(epcis_body, dict):
        raise ValueError(
            "EPCIS document must contain epcisBody"
        )

    events = epcis_body.get("eventList")

    if not isinstance(events, list) or not events:
        raise ValueError(
            "EPCIS eventList is empty or invalid"
        )

    successful_events = []
    failed_events = []

    for index, event in enumerate(events):

        if not isinstance(event, dict):
            failed_events.append({
                "index": index,
                "event_id": None,
                "error": "Event must be a JSON object",
            })
            continue

        event_id = (
            event.get("eventID")
            or event.get("id")
        )

        if not event_id:
            failed_events.append({
                "index": index,
                "event_id": None,
                "error": "Event ID is missing",
            })
            continue

        try:
            event_bytes = json.dumps(
                event,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")

            current_event_version = str(
                event.get(
                    "eventVersion",
                    event_version
                )
            )

            result = epcis_consumer.consume_and_persist(
                raw_payload=event_bytes,
                partner_id=partner_id,
                event_version=current_event_version,
            )

            successful_events.append({
                "event_id": event_id,
                "partner_id": partner_id,
                "event_version": current_event_version,
                "status": "PROCESSED_OR_ALREADY_STORED",
                "result": result,
            })


        except EPCISPayloadConflictError:
            logger.exception(
                "EPCIS payload identity conflict for event %s",
                event_id,
            )
            raise





        
        except Exception as exc:
            logger.exception(
                "Failed to process EPCIS event %s",
                event_id,
            )

            failed_events.append({
                "index": index,
                "event_id": event_id,
                "partner_id": partner_id,
                "error": str(exc),
            })

    total = len(events)
    succeeded = len(successful_events)
    failed = len(failed_events)

    if failed == 0:
        status = "SUCCESS"
    elif succeeded > 0:
        status = "PARTIAL_SUCCESS"
    else:
        status = "FAILED"

    result = {
        "status": status,
        "total_events": total,
        "successful_events": succeeded,
        "failed_events": failed,
        "results": successful_events,
        "errors": failed_events,
    }

    if failed:
        raise EPCISBatchProcessingError(result)

    return result
