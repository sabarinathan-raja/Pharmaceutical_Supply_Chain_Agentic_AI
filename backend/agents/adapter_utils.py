
from typing import Any

from backend.domain.schemas.agent_contract import AgentOutput


def normalize_agent_result(
    agent_id: str,
    raw_result: Any
) -> dict:

    if isinstance(raw_result, AgentOutput):
        return raw_result.model_dump()

    if raw_result is None:
        raw_result = {}

    if not isinstance(raw_result, dict):
        raw_result = {
            "details": {
                "raw_result": str(raw_result)
            }
        }

    result = {
        "status": raw_result.get("status", "COMPLETED"),
        "findings": raw_result.get("findings", []),
        "evidence_refs": raw_result.get("evidence_refs", []),
        "missing_data": raw_result.get("missing_data", []),
        "confidence": raw_result.get("confidence"),
        "reason_codes": raw_result.get("reason_codes", []),
        "tool_trace_ids": raw_result.get("tool_trace_ids", []),
        "model_version": raw_result.get(
            "model_version", "not_specified"
        ),
        "prompt_version": raw_result.get(
            "prompt_version", "not_applicable"
        ),
        "details": raw_result.get("details", {})
    }

    # Keep the source Agent visible in each finding.
    normalized_findings = []

    for index, finding in enumerate(
        result["findings"], start=1
    ):

        if isinstance(finding, str):
            finding = {
                "description": finding
            }

        if not isinstance(finding, dict):
            finding = {
                "description": str(finding)
            }

        finding = dict(finding)

        finding.setdefault(
            "finding_id",
            f"{agent_id}-F-{index}"
        )

        finding.setdefault(
            "source_agent",
            agent_id
        )

        finding.setdefault(
            "evidence_refs",
            []
        )

        finding.setdefault(
            "uncertainty",
            "Not specified by source Agent"
        )
        finding.setdefault("category", "GENERAL")
        finding.setdefault("description", "Finding description unavailable")
        finding.setdefault("severity", "REVIEW")
        finding.setdefault("reason_code", None)

        
        normalized_findings.append(finding)

    result["findings"] = normalized_findings

    return AgentOutput.model_validate(result).model_dump()
