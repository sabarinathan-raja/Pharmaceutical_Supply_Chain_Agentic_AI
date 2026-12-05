
from typing import Any

from backend.agents.identity_agent import identify_product
from backend.domain.schemas.agent_contract import (
    AgentFinding,
    AgentOutput,
)
from backend.database.connection import SessionLocal


def run(payload: dict[str, Any]) -> dict[str, Any]:
    """
    A02 - Product Identity Adapter.

    Connects normalized EPCIS events with the
    database-backed Product Identity Agent.
    """

    context = payload.get("context", {}) or {}

    if not isinstance(context, dict):
        context = {}

    # --------------------------------------
    # 1. Collect product information
    # --------------------------------------

    supplied_product_data = context.get(
        "product_data", {}
    ) or {}

    if not isinstance(supplied_product_data, dict):
        supplied_product_data = {}

    product_data = {
        "gtin": (
            supplied_product_data.get("gtin")
            or context.get("product_gtin")
        ),
        "serial_number": (
            supplied_product_data.get("serial_number")
            or context.get("serial_number")
        ),
        "batch_number": (
            supplied_product_data.get("batch_number")
            or context.get("batch_number")
        ),
        "expiry_date": (
            supplied_product_data.get("expiry_date")
            or context.get("expiry_date")
        ),
    }

    # --------------------------------------
    # 2. Validate required identity fields
    # --------------------------------------

    required_fields = [
        "gtin",
        "serial_number",
        "batch_number",
        "expiry_date",
    ]

    missing_data = [
        field
        for field in required_fields
        if product_data.get(field) is None
        or (
            isinstance(product_data.get(field), str)
            and not product_data.get(field).strip()
        )
    ]

    if missing_data:
        return AgentOutput(
            status="REVIEW_REQUIRED",
            missing_data=missing_data,
            reason_codes=["IDENTITY_INPUT_INCOMPLETE"],
            confidence=0.0,
            details={
                "agent": "A02_PRODUCT_IDENTITY",
                "message": (
                    "Required product identity information is missing."
                ),
                "missing_fields": missing_data,
                "product_data": product_data,
            },
        ).model_dump()

    # --------------------------------------
    # 3. Collect normalized EPCIS identifiers
    # --------------------------------------

    normalized_events = context.get(
        "normalized_events", []
    ) or []

    if not isinstance(normalized_events, list):
        normalized_events = []

    epc_list = []

    for normalized_event in normalized_events:

        if not isinstance(normalized_event, dict):
            continue

        event_epcs = normalized_event.get(
            "epc_list", []
        ) or []

        if isinstance(event_epcs, list):
            epc_list.extend(
                epc
                for epc in event_epcs
                if isinstance(epc, str) and epc.strip()
            )

    # Remove duplicate EPC identifiers.
    epc_list = list(dict.fromkeys(epc_list))

    # --------------------------------------
    # 4. Prepare identity agent input
    # --------------------------------------

    identity_input = {
        **product_data,
        "epc_list": epc_list,
    }

    # --------------------------------------
    # 5. Execute identity agent
    # --------------------------------------

    db = None

    try:
        db = SessionLocal()

        identity_result = identify_product(
            event=identity_input,
            db=db,
        )

        if not isinstance(identity_result, dict):
            raise TypeError(
                "Identity agent must return a dictionary."
            )

        identity_status = identity_result.get(
            "status",
            "REVIEW_REQUIRED",
        )

        reason_codes = identity_result.get(
            "reason_codes", []
        )

        if not isinstance(reason_codes, list):
            reason_codes = []

        # ----------------------------------
        # 6. Convert findings
        # ----------------------------------

        findings = []

        identity_findings = identity_result.get(
            "findings", []
        )

        if not isinstance(identity_findings, list):
            identity_findings = []

        for index, finding in enumerate(identity_findings):

            description = (
                finding
                if isinstance(finding, str)
                else str(finding)
            )

            reason_code = (
                reason_codes[index]
                if index < len(reason_codes)
                else "IDENTITY_REVIEW_REQUIRED"
            )

            findings.append(
                AgentFinding(
                    finding_id=f"A02-F-{index + 1:04d}",
                    category="PRODUCT_IDENTITY",
                    description=description,
                    severity="WARNING",
                    source_agent="A02",
                    evidence_refs=[],
                    reason_code=str(reason_code),
                    uncertainty=(
                        "Identity assessment requires review "
                        "against product master data."
                    ),
                )
            )

        # ----------------------------------
        # 7. Determine AgentOutput status
        # ----------------------------------

        if identity_status == "IDENTITY_RESOLVED":
            output_status = "COMPLETED"
            confidence = 0.95

        elif identity_status == "FAILED":
            output_status = "FAILED"
            confidence = 0.0

        else:
            output_status = "REVIEW_REQUIRED"
            confidence = 0.5

        # ----------------------------------
        # 8. Build standard AgentOutput
        # ----------------------------------

        output = AgentOutput(
            status=output_status,
            findings=findings,
            evidence_refs=[],
            missing_data=[],
            reason_codes=reason_codes,
            confidence=confidence,
            details={
                "agent": "A02_PRODUCT_IDENTITY",
                "identity_status": identity_status,
                "identity_result": identity_result,
                "product_data": product_data,
                "epc_identifiers_received": len(epc_list),
            },
        )

        return output.model_dump()

    except Exception as exc:

        return AgentOutput(
            status="FAILED",
            reason_codes=["IDENTITY_AGENT_ERROR"],
            confidence=0.0,
            details={
                "agent": "A02_PRODUCT_IDENTITY",
                "error": str(exc),
            },
        ).model_dump()

    finally:
        if db is not None:
            db.close()
