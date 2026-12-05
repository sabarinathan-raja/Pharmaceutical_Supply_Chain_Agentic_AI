
from datetime import date
from typing import Any

from pydantic import ValidationError

from backend.domain.schemas.epcis import EPCISEvent
from backend.domain.schemas.agent_contract import (
    AgentFinding,
    AgentOutput,
)


def validate_event(payload: dict[str, Any]) -> dict[str, Any]:
    """
    Validate incoming EPCIS event against the EPCIS schema.
    """

    reason_codes = []

    try:
        event = EPCISEvent.model_validate(payload)

    except ValidationError as error:
        return {
            "status": "QUARANTINED",
            "reason_codes": ["SCHEMA_VALIDATION_FAILED"],
            "details": error.errors(),
        }

    # GTIN basic format validation
    if (
        not event.gtin.isdigit()
        or len(event.gtin) not in (8, 12, 13, 14)
    ):
        reason_codes.append("INVALID_GTIN_FORMAT")

    # Serial number validation
    if not event.serial_number.strip():
        reason_codes.append("MISSING_SERIAL_NUMBER")

    # Batch validation
    if not event.batch_number.strip():
        reason_codes.append("MISSING_BATCH_NUMBER")

    # Expiry date validation
    try:
        expiry = date.fromisoformat(event.expiry_date)

        if expiry < date.today():
            reason_codes.append("PRODUCT_EXPIRED")

    except ValueError:
        reason_codes.append("INVALID_EXPIRY_DATE")

    if reason_codes:
        return {
            "status": "QUARANTINED",
            "reason_codes": reason_codes,
        }

    return {
        "status": "VALIDATED",
        "reason_codes": [],
        "validated_request": event.model_dump(mode="json"),
    }


def run(payload: dict[str, Any]) -> dict[str, Any]:
    """
    A01 - Intake and Validation Agent.

    Registry-compatible adapter.
    Accepts AgentInput.model_dump() and returns AgentOutput.
    """

    context = payload.get("context", {}) or {}

    if not isinstance(context, dict):
        context = {}

    # --------------------------------------
    # 1. Extract incoming EPCIS event
    # --------------------------------------

    epcis_event = (
        context.get("epcis_event")
        or context.get("request")
        or payload.get("epcis_event")
        or payload.get("request")
        or {}
    )

    if not isinstance(epcis_event, dict):
        return AgentOutput(
            status="REVIEW_REQUIRED",
            reason_codes=["INVALID_INTAKE_PAYLOAD"],
            confidence=0.0,
            details={
                "agent": "A01_INTAKE_VALIDATION",
                "message": "EPCIS event must be a dictionary.",
            },
        ).model_dump()

    if not epcis_event:
        return AgentOutput(
            status="REVIEW_REQUIRED",
            missing_data=["epcis_event"],
            reason_codes=["EPCIS_EVENT_MISSING"],
            confidence=0.0,
            details={
                "agent": "A01_INTAKE_VALIDATION",
                "message": "No EPCIS event was supplied.",
            },
        ).model_dump()

    # --------------------------------------
    # 2. Validate EPCIS event
    # --------------------------------------

    try:
        validation_result = validate_event(epcis_event)

        validation_status = validation_result.get("status")

        reason_codes = validation_result.get(
            "reason_codes", []
        )

        if not isinstance(reason_codes, list):
            reason_codes = []

        # ----------------------------------
        # 3. Build findings
        # ----------------------------------

        findings = []

        validation_errors = validation_result.get(
            "details", []
        )

        if isinstance(validation_errors, list):
            for error in validation_errors:
                if isinstance(error, dict):
                    field = ".".join(
                        str(item)
                        for item in error.get("loc", [])
                    )

                    description = (
                        f"Invalid EPCIS field '{field}': "
                        f"{error.get('msg', 'Validation failed')}"
                    )

                    findings.append(
                        AgentFinding(
                            finding_id=f"A01-F-{len(findings) + 1:04d}",
                            category="EPCIS_SCHEMA_VALIDATION",
                            description=description,
                            severity="WARNING",
                            source_agent="A01",
                            reason_code="SCHEMA_VALIDATION_FAILED",
                            uncertainty=(
                                "Input requires correction and revalidation."
                            ),
                        )
                    )

        for index, reason_code in enumerate(reason_codes):

            findings.append(
                AgentFinding(
                    finding_id=f"A01-F-{len(findings) + 1:04d}",
                    category="EPCIS_INTAKE_VALIDATION",
                    description=(
                        f"EPCIS intake validation detected: {reason_code}"
                    ),
                    severity="WARNING",
                    source_agent="A01",
                    reason_code=str(reason_code),
                    uncertainty=(
                        "The submitted event has not passed intake validation."
                    ),
                )
            )

        # ----------------------------------
        # 4. Determine AgentOutput status
        # ----------------------------------

        if validation_status == "VALIDATED":
            output_status = "COMPLETED"
            confidence = 1.0

        else:
            output_status = "REVIEW_REQUIRED"
            confidence = 0.0

        # ----------------------------------
        # 5. Build standard AgentOutput
        # ----------------------------------

        return AgentOutput(
            status=output_status,
            findings=findings,
            evidence_refs=[],
            missing_data=[],
            reason_codes=reason_codes,
            confidence=confidence,
            details={
                "agent": "A01_INTAKE_VALIDATION",
                "validation_status": validation_status,
                "validated_event": validation_result.get(
                    "validated_request"
                ),
                "validation_details": validation_errors,
            },
        ).model_dump()

    except Exception as exc:

        return AgentOutput(
            status="FAILED",
            reason_codes=["INTAKE_VALIDATION_ERROR"],
            confidence=0.0,
            details={
                "agent": "A01_INTAKE_VALIDATION",
                "error": str(exc),
            },
        ).model_dump()
