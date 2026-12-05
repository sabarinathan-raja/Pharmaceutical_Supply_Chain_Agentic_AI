
from datetime import date, datetime

from sqlalchemy.orm import Session

from backend.domain.services.normalizer import (
    normalize_epcis_event,
)

from backend.agents.identity_agent import identify_product


def _parse_expiry_date(value):
    """
    Convert expiry date input into Python date.
    """

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ValueError(
                "Invalid expiry date format. Use YYYY-MM-DD"
            )

    raise ValueError("Expiry date is required")


def process_identity_pipeline(
    validated_event: dict,
    product_data: dict,
    db: Session,
):
    """
    Connect EPCIS normalization with database-backed
    Product Identity Agent (A02).

    product_data must contain:
        gtin
        serial_number
        batch_number
        expiry_date
    """

    if not isinstance(validated_event, dict):
        raise ValueError("validated_event must be a dictionary")

    if not isinstance(product_data, dict):
        raise ValueError("product_data must be a dictionary")

    required_fields = [
        "gtin",
        "serial_number",
        "batch_number",
        "expiry_date",
    ]

    missing_fields = [
        field
        for field in required_fields
        if product_data.get(field) is None
        or str(product_data.get(field)).strip() == ""
    ]

    if missing_fields:
        raise ValueError(
            f"Missing identity fields: {missing_fields}"
        )

    # STEP 1: Normalize EPCIS event
    normalized_event = normalize_epcis_event(
        validated_event
    )

    # STEP 2: Prepare Identity Agent input
    identity_input = {
        "gtin": str(product_data["gtin"]).strip(),
        "serial_number": str(
            product_data["serial_number"]
        ).strip(),
        "batch_number": str(
            product_data["batch_number"]
        ).strip(),
        "expiry_date": _parse_expiry_date(
            product_data["expiry_date"]
        ),
        "location": product_data.get("location"),
        "event_time": normalized_event["event_time_utc"],
    }

    # STEP 3: Execute database-backed Identity Agent
    identity_result = identify_product(
        event=identity_input,
        db=db,
    )

    # STEP 4: Return combined result
    return {
        "agent": "A02_PRODUCT_IDENTITY",
        "event_id": normalized_event.get("event_id"),
        "normalized_event": normalized_event,
        "identity_result": identity_result,
        "identity_status": identity_result.get("status"),
        "requires_review": (
            identity_result.get("status") != "IDENTITY_RESOLVED"
        ),
    }
