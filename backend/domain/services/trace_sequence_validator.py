
from datetime import datetime, timezone


SHIPPING_STEPS = {
    "shipping",
    "departing",
}

RECEIVING_STEPS = {
    "receiving",
    "arriving",
}


def normalize_business_step(value):
    """
    Normalize EPCIS business-step values.

    Supports:
    shipping
    urn:epcglobal:cbv:bizstep:shipping
    https://ref.gs1.org/cbv/BizStep-shipping
    """

    if not value:
        return "unknown"

    step = str(value).strip().rstrip("/")

    if "/" in step:
        step = step.split("/")[-1]

    if ":" in step:
        step = step.split(":")[-1]

    if step.lower().startswith("bizstep-"):
        step = step[len("bizstep-"):]

    return step.lower().replace("-", "_")


def parse_event_time(value):
    """Convert an ISO timestamp or datetime into UTC."""

    if isinstance(value, datetime):
        parsed = value

    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(
                value.replace("Z", "+00:00")
            )
        except ValueError:
            return None

    else:
        return None

    if parsed.tzinfo is None:
        # Assumption: naive database timestamps are stored in UTC.
        parsed = parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)


def validate_trace_sequence(events: list):
    """
    Validate event chronology, duplicate event identities,
    and basic shipping/receiving sequence.

    This is a traceability review mechanism,
    not proof of product authenticity or safety.
    """

    if not isinstance(events, list):
        raise ValueError("Events must be provided as a list")

    findings = []
    valid_events = []
    seen_event_ids = set()

    # STEP 1: Validate individual events.
    for index, event in enumerate(events):

        if not isinstance(event, dict):
            findings.append({
                "reason_code": "INVALID_EVENT",
                "description": "Event must be a dictionary",
                "event_index": index,
            })
            continue

        event_id = event.get("event_id")
        partner_id = event.get("partner_id")

        if not event_id:
            findings.append({
                "reason_code": "MISSING_EVENT_ID",
                "description": "Event ID is missing",
                "event_index": index,
            })
        else:
            # Event IDs are scoped to the trading partner.
            event_identity = (
                partner_id or "__UNASSIGNED__",
                event_id,
            )

            if event_identity in seen_event_ids:
                findings.append({
                    "reason_code": "DUPLICATE_EVENT_ID",
                    "description": (
                        f"Duplicate event ID for partner: {event_id}"
                    ),
                    "event_id": event_id,
                    "partner_id": partner_id,
                })
                continue

            seen_event_ids.add(event_identity)

        event_time = parse_event_time(
            event.get("event_time_utc")
        )

        if event_time is None:
            findings.append({
                "reason_code": "INVALID_EVENT_TIMESTAMP",
                "description": (
                    "Event timestamp is missing or invalid"
                ),
                "event_id": event_id,
            })
            continue

        valid_events.append({
            **event,
            "_parsed_time": event_time,
            "_normalized_step": normalize_business_step(
                event.get("biz_step")
            ),
        })

    # STEP 2: Check original input order.
    for previous, current in zip(
        valid_events,
        valid_events[1:],
    ):
        if current["_parsed_time"] < previous["_parsed_time"]:
            findings.append({
                "reason_code": "EVENT_ORDER_MISMATCH",
                "description": (
                    "Events were received in non-chronological order"
                ),
                "previous_event_id": previous.get("event_id"),
                "current_event_id": current.get("event_id"),
            })

    # STEP 3: Build chronological timeline.
    timeline = sorted(
        valid_events,
        key=lambda item: (
            item["_parsed_time"],
            str(item.get("event_id") or ""),
        ),
    )

    # STEP 4: Validate shipping and receiving.
    pending_shipments = []

    for event in timeline:

        step = event["_normalized_step"]
        event_id = event.get("event_id")
        partner_id = event.get("partner_id")
        location = event.get("location", "UNKNOWN")

        if step in SHIPPING_STEPS:

            pending_shipments.append({
                "event_id": event_id,
                "partner_id": partner_id,
                "shipping_time": event["_parsed_time"],
                "shipping_location": location,
            })

        elif step in RECEIVING_STEPS:

            # Match against an earlier unmatched shipment.
            shipment_index = next(
                (
                    index
                    for index, shipment in enumerate(
                        pending_shipments
                    )
                    if shipment["shipping_time"] <= event["_parsed_time"]
                    and shipment["partner_id"] == partner_id
                ),
                None,
            )

            if shipment_index is None:
                findings.append({
                    "reason_code": "RECEIVING_WITHOUT_SHIPPING",
                    "description": (
                        "Receiving event has no earlier unmatched "
                        "shipping event for the same partner"
                    ),
                    "event_id": event_id,
                    "partner_id": partner_id,
                    "receiving_location": location,
                })

            else:
                pending_shipments.pop(shipment_index)

    # STEP 5: Report unmatched shipments.
    for shipment in pending_shipments:

        findings.append({
            "reason_code": "SHIPMENT_AWAITING_RECEIPT",
            "description": (
                "No matching receiving event found in the "
                "available event history; shipment may be in transit"
            ),
            "shipping_event_id": shipment["event_id"],
            "partner_id": shipment["partner_id"],
            "shipping_location": shipment["shipping_location"],
        })

    # STEP 6: Build clean JSON-compatible timeline.
    clean_timeline = []

    for event in timeline:

        clean_timeline.append({
            "event_id": event.get("event_id"),
            "event_time_utc": event["_parsed_time"].isoformat(),
            "biz_step": event.get("biz_step"),
            "location": event.get("location", "UNKNOWN"),
            "partner_id": event.get("partner_id"),
            "epc_list": event.get("epc_list", []),
        })

    return {
        "status": (
            "TRACE_VALID"
            if not findings
            else "TRACE_REVIEW_REQUIRED"
        ),
        "total_events_received": len(events),
        "valid_events": len(clean_timeline),
        "timeline": clean_timeline,
        "findings": findings,
        "finding_count": len(findings),
    }
