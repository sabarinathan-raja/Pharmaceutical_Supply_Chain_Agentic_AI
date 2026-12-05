
from typing import Any

from backend.database.connection import SessionLocal

from backend.domain.services.traceability_db_service import (
    run_database_traceability,
)

from backend.domain.schemas.agent_contract import (
    AgentFinding,
    AgentOutput,
)


def _extract_identity_result(
    identity_result: dict[str, Any],
) -> dict[str, Any]:
    """
    Extract the actual A02 identity result from AgentOutput.
    Supports direct and nested adapter results.
    """

    if not isinstance(identity_result, dict):
        return {}

    details = identity_result.get("details", {})

    if not isinstance(details, dict):
        details = {}

    nested_result = details.get("identity_result")

    if isinstance(nested_result, dict):
        return nested_result

    if identity_result.get("status") == "IDENTITY_RESOLVED":
        return identity_result

    if details.get("status") == "IDENTITY_RESOLVED":
        return details

    return {
        "status": "REVIEW_REQUIRED",
        "reason": "A02 identity result is missing or unresolved.",
        "reason_codes": ["IDENTITY_RESULT_NOT_FOUND"],
    }


def _convert_findings(
    trace_result: dict[str, Any],
) -> list[AgentFinding]:
    """
    Convert traceability findings into AgentFinding objects.
    """

    findings = []

    trace_details = trace_result.get(
        "traceability_result", {}
    )

    sequence_details = trace_result.get(
        "sequence_validation", {}
    )

    sources = [
        ("TRACEABILITY", trace_details),
        ("SEQUENCE_VALIDATION", sequence_details),
    ]

    counter = 1

    for category, source in sources:

        if not isinstance(source, dict):
            continue

        source_findings = source.get("findings", [])

        if not isinstance(source_findings, list):
            continue

        for finding in source_findings:

            if isinstance(finding, str):
                finding = {"description": finding}

            elif not isinstance(finding, dict):
                finding = {"description": str(finding)}

            description = finding.get(
                "description",
                "Traceability finding requires review.",
            )

            reason_code = finding.get(
                "reason_code"
            ) or "TRACEABILITY_REVIEW_REQUIRED"

            event_id = finding.get("event_id")

            evidence_refs = (
                [str(event_id)]
                if event_id
                else []
            )

            findings.append(
                AgentFinding(
                    finding_id=f"A03-F-{counter:04d}",
                    category=category,
                    description=str(description),
                    severity=str(
                        finding.get("severity", "WARNING")
                    ),
                    source_agent="A03",
                    evidence_refs=evidence_refs,
                    reason_code=str(reason_code),
                    
                    uncertainty="Traceability assessment requires review against source EPCIS evidence."
                )
            )

            counter += 1

    return findings


def run(payload: dict[str, Any]) -> dict[str, Any]:
    """
    A03 - Traceability Adapter.

    Executes database-backed traceability and returns
    a validated AgentOutput-compatible dictionary.
    """

    if not isinstance(payload, dict):
        raise ValueError(
            "A03 payload must be a dictionary."
        )

    context = payload.get("context", {})

    if not isinstance(context, dict):
        raise ValueError(
            "A03 context must be a dictionary."
        )

    # --------------------------------------
    # 1. Extract A02 identity result
    # --------------------------------------

    raw_identity_result = context.get(
        "identity_result", {}
    )

    identity_result = _extract_identity_result(
        raw_identity_result
    )

    # --------------------------------------
    # 2. Validate identity before trace
    # --------------------------------------

    if identity_result.get("status") != "IDENTITY_RESOLVED":

        return AgentOutput(
            status="SKIPPED",
            findings=[],
            evidence_refs=[],
            missing_data=["Resolved product identity"],
            reason_codes=["IDENTITY_NOT_RESOLVED"],
            confidence=0.0,
            details={
                "agent": "A03_TRACEABILITY",
                "message": (
                    "Traceability cannot proceed without "
                    "a resolved product identity."
                ),
                "identity_result": identity_result,
            },
        ).model_dump()

    db = SessionLocal()

    try:

        # ----------------------------------
        # 3. Execute database traceability
        # ----------------------------------

        trace_result = run_database_traceability(
            db=db,
            identity_result=identity_result,
        )

        if not isinstance(trace_result, dict):
            raise TypeError(
                "Traceability service must return a dictionary."
            )

        trace_details = trace_result.get(
            "traceability_result", {}
        )

        sequence_details = trace_result.get(
            "sequence_validation", {}
        )

        if not isinstance(trace_details, dict):
            trace_details = {}

        if not isinstance(sequence_details, dict):
            sequence_details = {}

        # ----------------------------------
        # 4. Convert findings
        # ----------------------------------

        findings = _convert_findings(trace_result)

        # ----------------------------------
        # 5. Collect evidence references
        # ----------------------------------

        evidence_refs = []

        trace_evidence = trace_details.get(
            "evidence_refs", []
        )

        if isinstance(trace_evidence, list):
            evidence_refs.extend(
                str(ref)
                for ref in trace_evidence
                if ref
            )

        timeline = sequence_details.get(
            "timeline", []
        )

        if isinstance(timeline, list):

            for event in timeline:

                if not isinstance(event, dict):
                    continue

                event_id = event.get("event_id")

                if event_id:
                    evidence_refs.append(str(event_id))

        evidence_refs = list(dict.fromkeys(evidence_refs))

        # ----------------------------------
        # 6. Determine execution status
        # ----------------------------------

        execution_status = trace_result.get("status")

        if execution_status == "IDENTITY_NOT_RESOLVED":
            agent_status = "SKIPPED"

        elif execution_status in {
            "INVALID_IDENTITY_RESULT",
            "FAILED",
        }:
            agent_status = "FAILED"

        else:
            agent_status = "COMPLETED"

        # ----------------------------------
        # 7. Collect reason codes
        # ----------------------------------

        reason_codes = list(
            dict.fromkeys(
                finding.reason_code
                for finding in findings
                if finding.reason_code
            )
        )

        # ----------------------------------
        # 8. Build AgentOutput
        # ----------------------------------

        output = AgentOutput(
            status=agent_status,
            findings=findings,
            evidence_refs=evidence_refs,
            missing_data=[],
            reason_codes=reason_codes,
            confidence=0.5,
            tool_trace_ids=[],
            model_version="deterministic",
            prompt_version="not_applicable",
            details={
                "agent": "A03_TRACEABILITY",
                "execution_status": execution_status,
                "gtin": trace_result.get("gtin"),
                "serial_number": trace_result.get(
                    "serial_number"
                ),
                "events_found": trace_result.get(
                    "events_found", 0
                ),
                "traceability_result": trace_details,
                "sequence_validation": sequence_details,
            },
        )

        return output.model_dump()

    except Exception:

        db.rollback()
        raise

    finally:
        db.close()
