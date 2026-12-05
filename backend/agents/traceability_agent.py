
from datetime import datetime, timezone


EXPECTED_STEPS = [
    "COMMISSIONING",
    "PACKING",
    "SHIPPING",
    "RECEIVING",
    "DISPENSING",
]


def parse_event_time(value):
    """Convert string or datetime timestamp into UTC datetime."""

    if isinstance(value, datetime):
        dt = value

    elif isinstance(value, str):
        dt = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

    else:
        raise ValueError("Invalid EPCIS event timestamp")

    if dt.tzinfo is None:
        raise ValueError(
            "Event timestamp must include timezone"
        )

    return dt.astimezone(timezone.utc)


def normalize_business_step(value):
    """Normalize EPCIS business-step values."""

    if not value:
        return "UNKNOWN"

    step = str(value).strip().rstrip("/")

    # Handle EPCIS CBV URI values.
    if "/" in step:
        step = step.split("/")[-1]

    if ":" in step:
        step = step.split(":")[-1]

    return step.upper()


def reconstruct_trace(
    serial_number: str,
    events: list,
    expected_steps=None,
):
    """
    Reconstruct a serialized product's supply-chain timeline.

    This function creates trace evidence.
    It does not declare a product counterfeit or unsafe.
    """

    timeline = []
    findings = []
    evidence_refs = []
    relevant_events = []

    # 1. Filter events for the requested serial.
    for event in events:

        identifiers = event.get("epc_list", [])

        if serial_number in identifiers:
            relevant_events.append(event)

    if not relevant_events:
        return {
            "status": "NO_TRACE_FOUND",
            "serial_number": serial_number,
            "timeline": [],
            "observed_steps": [],
            "missing_steps": [],
            "findings": [
                {
                    "reason_code": "NO_TRACE_FOUND",
                    "description": "No events found for this serial",
                }
            ],
            "evidence_refs": [],
        }

    # 2. Validate timestamps and sort chronologically.
    try:
        relevant_events.sort(
            key=lambda event: parse_event_time(
                event["event_time_utc"]
            )
        )
    except (KeyError, TypeError, ValueError) as exc:
        return {
            "status": "TRACE_REVIEW_REQUIRED",
            "serial_number": serial_number,
            "timeline": [],
            "observed_steps": [],
            "missing_steps": [],
            "findings": [
                {
                    "reason_code": "INVALID_EVENT_TIMESTAMP",
                    "description": str(exc),
                }
            ],
            "evidence_refs": [],
        }

    # 3. Build timeline and collect evidence.
    observed_steps = []

    for event in relevant_events:

        step = normalize_business_step(
            event.get("biz_step")
        )

        location = event.get("location") or "UNKNOWN"

        timestamp = parse_event_time(
            event["event_time_utc"]
        ).isoformat()

        timeline.append({
            "event_id": event.get("event_id"),
            "event_time": timestamp,
            "business_step": step,
            "location": location,
            "partner_id": event.get("partner_id"),
        })

        observed_steps.append(step)

        if event.get("event_id"):
            evidence_refs.append(event["event_id"])

    # 4. Detect repeated consecutive business steps.
    for index in range(1, len(observed_steps)):

        if observed_steps[index] == observed_steps[index - 1]:

            findings.append({
                "reason_code": "REPEATED_EVENT_STEP",
                "description": (
                    f"Consecutive repeated step: "
                    f"{observed_steps[index]}"
                ),
                "event_id": timeline[index].get("event_id"),
            })

    # 5. Check expected milestones only when supplied.
    # Do not assume every product follows every milestone.
    required_steps = (
        expected_steps
        if expected_steps is not None
        else []
    )

    missing_steps = [
        step
        for step in required_steps
        if normalize_business_step(step) not in observed_steps
    ]

    for step in missing_steps:

        findings.append({
            "reason_code": "MISSING_MILESTONE",
            "description": (
                f"Expected milestone missing: {step}"
            ),
        })

    # 6. Detect receiving without a prior shipping event.
    shipping_index = next(
        (
            index
            for index, step in enumerate(observed_steps)
            if step == "SHIPPING"
        ),
        None,
    )

    receiving_index = next(
        (
            index
            for index, step in enumerate(observed_steps)
            if step == "RECEIVING"
        ),
        None,
    )

    if (
        receiving_index is not None
        and (
            shipping_index is None
            or shipping_index > receiving_index
        )
    ):
        findings.append({
            "reason_code": "RECEIVING_WITHOUT_PRIOR_SHIPPING",
            "description": (
                "Receiving event exists without a prior shipping event"
            ),
        })

    # 7. Detect dispensing without a prior receiving event.
    dispensing_index = next(
        (
            index
            for index, step in enumerate(observed_steps)
            if step == "DISPENSING"
        ),
        None,
    )

    if (
        dispensing_index is not None
        and (
            receiving_index is None
            or receiving_index > dispensing_index
        )
    ):
        findings.append({
            "reason_code": "DISPENSING_WITHOUT_PRIOR_RECEIVING",
            "description": (
                "Dispensing event exists without a prior receiving event"
            ),
        })

    # 8. Final result.
    return {
        "status": (
            "TRACE_COMPLETE"
            if not findings
            else "TRACE_REVIEW_REQUIRED"
        ),
        "serial_number": serial_number,
        "timeline": timeline,
        "observed_steps": observed_steps,
        "missing_steps": missing_steps,
        "findings": findings,
        "evidence_refs": evidence_refs,
    }
