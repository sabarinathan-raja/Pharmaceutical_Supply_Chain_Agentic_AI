
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.models import (
    SerializedItem,
    LotBatch,
)

from backend.domain.services.epc_identifier_service import (
    extract_epc_list,
)

from backend.agents.identity_agent import identify_product


def process_epcis_identity_batch(
    validated_event: dict,
    db: Session,
):
    """
    Extract multiple SGTIN identifiers from an EPCIS event,
    retrieve registered batch details, and validate each
    serialized item using Identity Agent A02.
    """

    if not isinstance(validated_event, dict):
        raise ValueError("validated_event must be a dictionary")

    epc_list = validated_event.get("epcList", [])

    extraction_result = extract_epc_list(epc_list)

    identity_results = []

    for identifier in extraction_result["identifiers"]:

        gtin = identifier["gtin"]
        serial_number = identifier["serial_number"]

        # Step 1: Find registered serialized item.
        serialized_item = db.scalar(
            select(SerializedItem).where(
                SerializedItem.gtin == gtin,
                SerializedItem.serial == serial_number,
            )
        )

        if not serialized_item:
            identity_results.append({
                "gtin": gtin,
                "serial_number": serial_number,
                "status": "UNRESOLVED",
                "findings": [
                    "Serial number not found in Product Master"
                ],
                "reason_codes": ["UNKNOWN_SERIAL"],
            })
            continue

        # Step 2: Find the batch linked to this serial.
        batch = None

        if serialized_item.lot_id:
            batch = db.get(
                LotBatch,
                serialized_item.lot_id,
            )

        if not batch:
            identity_results.append({
                "gtin": gtin,
                "serial_number": serial_number,
                "status": "UNRESOLVED",
                "findings": [
                    "Registered serial has no valid batch association"
                ],
                "reason_codes": ["MISSING_BATCH_ASSOCIATION"],
            })
            continue

        # Step 3: Prepare trusted master data for A02.
        identity_input = {
            "gtin": gtin,
            "serial_number": serial_number,
            "batch_number": batch.batch_no,
            "expiry_date": batch.expiry_date,
            "location": validated_event.get("bizLocation"),
            "event_time": validated_event.get("eventTime"),
        }

        # Step 4: Execute Identity Agent.
        try:
            result = identify_product(
                event=identity_input,
                db=db,
            )

            identity_results.append({
                "gtin": gtin,
                "serial_number": serial_number,
                "batch_number": batch.batch_no,
                "identity_result": result,
                "status": result.get("status", "REVIEW_REQUIRED"),
            })

        except Exception as exc:
            identity_results.append({
                "gtin": gtin,
                "serial_number": serial_number,
                "status": "PROCESSING_ERROR",
                "findings": [
                    "Identity validation could not be completed"
                ],
                "error_type": type(exc).__name__,
            })

    resolved_count = sum(
        1 for item in identity_results
        if item["status"] == "IDENTITY_RESOLVED"
    )

    unresolved_count = sum(
        1 for item in identity_results
        if item["status"] == "UNRESOLVED"
    )

    review_count = sum(
        1 for item in identity_results
        if item["status"] == "REVIEW_REQUIRED"
    )

    error_count = sum(
        1 for item in identity_results
        if item["status"] == "PROCESSING_ERROR"
    )

    return {
        "agent": "A02_PRODUCT_IDENTITY",
        "event_id": validated_event.get("eventID"),
        "total_identifiers": extraction_result["count"],
        "resolved_count": resolved_count,
        "unresolved_count": unresolved_count,
        "review_count": review_count,
        "processing_error_count": error_count,
        "unsupported_identifiers": extraction_result["unsupported"],
        "results": identity_results,
    }
