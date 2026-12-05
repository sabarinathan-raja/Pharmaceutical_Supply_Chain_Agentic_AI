
from datetime import datetime, timezone


EVENT_TYPE_MAP = {
    "ObjectEvent": "OBJECT",
    "AggregationEvent": "AGGREGATION",
    "TransactionEvent": "TRANSACTION",
    "TransformationEvent": "TRANSFORMATION",
}


BIZ_STEP_MAP = {
    "commissioning": "COMMISSIONING",
    "packing": "PACKING",
    "shipping": "SHIPPING",
    "receiving": "RECEIVING",
    "storing": "STORING",
    "dispensing": "DISPENSING",
    "picking": "PICKING",
    "loading": "LOADING",
    "unloading": "UNLOADING",
    "inspecting": "INSPECTING",
    "destroying": "DESTROYING",
    "retail_selling": "RETAIL_SELLING",
}


def normalize_timestamp(value: str):
    """Convert an ISO timestamp into UTC."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError("Valid event timestamp is required")

    dt = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if dt.tzinfo is None:
        raise ValueError(
            "Timezone information is required"
        )

    return {
        "source_time": value,
        "normalized_time": dt.astimezone(
            timezone.utc
        ).isoformat(),
    }


def normalize_business_step(value: str):
    """Normalize short names and EPCIS CBV URI values."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError("Business step is required")

    step = value.strip().rstrip("/")

    # Extract the final URI component.
    if "/" in step:
        step = step.split("/")[-1]

    if ":" in step:
        step = step.split(":")[-1]

    # Handle GS1 CBV URI suffix.
    if step.lower().startswith("bizstep-"):
        step = step[len("bizstep-"):]

    normalized = step.lower().replace("-", "_")

    return BIZ_STEP_MAP.get(
        normalized,
        normalized.upper(),
    )


def normalize_epcis_event(payload: dict):
    """Normalize an EPCIS event without discarding raw evidence."""

    if not isinstance(payload, dict):
        raise ValueError("EPCIS payload must be a dictionary")

    event_type = payload.get("eventType")
    biz_step = payload.get("bizStep")

    if event_type not in EVENT_TYPE_MAP:
        raise ValueError("Unsupported EPCIS event type")

    normalized_step = normalize_business_step(biz_step)

    if not payload.get("eventTime"):
        raise ValueError("eventTime is required")

    event_time = normalize_timestamp(
        payload["eventTime"]
    )

    record_time = None

    if payload.get("recordTime"):
        record_time = normalize_timestamp(
            payload["recordTime"]
        )

    epc_list = payload.get("epcList", [])

    if not isinstance(epc_list, list):
        raise ValueError("epcList must be a list")

    return {
        "event_id": payload.get("eventID"),
        "event_type": EVENT_TYPE_MAP[event_type],
        "event_time_source": event_time["source_time"],
        "event_time_utc": event_time["normalized_time"],
        "record_time": record_time,
        "biz_step": normalized_step,
        "disposition": payload.get("disposition"),
        "epc_list": epc_list,
        "raw_payload": payload,
    }
