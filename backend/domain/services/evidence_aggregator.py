
from typing import Any


AGENT_ORDER = [
    "A02",
    "A03",
    "A04",
    "A05",
    "A06",
]


# ==========================================
# EVIDENCE REFERENCE NORMALIZATION
# ==========================================

def normalize_evidence_ref(ref: Any) -> str | None:
    """
    Convert evidence references into stable strings.
    """

    if ref is None:
        return None

    if isinstance(ref, str):
        return ref.strip() or None

    if isinstance(ref, dict):

        document_id = ref.get("document_id")

        if document_id:
            version = ref.get("version", "UNKNOWN")
            page = ref.get("page_number", "UNKNOWN")

            return (
                f"{document_id}:v{version}:page:{page}"
            )

        event_id = (
            ref.get("event_id")
            or ref.get("observation_id")
        )

        if event_id:
            return str(event_id)

        return str(ref)

    return str(ref)


def normalize_evidence_refs(refs: Any) -> list[str]:
    """
    Normalize a collection of evidence references.
    """

    if refs is None:
        return []

    if not isinstance(refs, (list, tuple, set)):
        refs = [refs]

    normalized = []

    for ref in refs:

        value = normalize_evidence_ref(ref)

        if value:
            normalized.append(value)

    return list(dict.fromkeys(normalized))


# ==========================================
# FINDING NORMALIZATION
# ==========================================

def normalize_finding(
    finding: Any,
    agent_id: str,
    index: int,
) -> dict:

    if isinstance(finding, str):

        return {
            "finding_id": f"{agent_id}-F-{index:04d}",
            "category": "GENERAL",
            "description": finding,
            "severity": "REVIEW",
            "source_agent": agent_id,
            "evidence_refs": [],
            "reason_code": None,
            "uncertainty": "Not specified by source agent",
        }

    if not isinstance(finding, dict):

        return {
            "finding_id": f"{agent_id}-F-{index:04d}",
            "category": "GENERAL",
            "description": str(finding),
            "severity": "REVIEW",
            "source_agent": agent_id,
            "evidence_refs": [],
            "reason_code": None,
            "uncertainty": "Unsupported finding format",
        }

    return {
        "finding_id": finding.get(
            "finding_id",
            f"{agent_id}-F-{index:04d}",
        ),
        "category": finding.get(
            "category",
            "GENERAL",
        ),
        "description": finding.get(
            "description",
            finding.get("supporting_text", ""),
        ),
        "severity": finding.get(
            "severity",
            "REVIEW",
        ),
        "source_agent": agent_id,
        "evidence_refs": normalize_evidence_refs(
            finding.get("evidence_refs", [])
        ),
        "reason_code": finding.get("reason_code"),
        "uncertainty": finding.get(
            "uncertainty",
            "Not specified by source agent",
        ),
    }


# ==========================================
# AGENT OUTPUT AGGREGATION
# ==========================================

def aggregate_agent_outputs(
    agent_results: dict[str, dict],
) -> dict:

    all_findings = []
    all_evidence_refs = []
    all_missing_data = []
    all_reason_codes = []

    agent_statuses = {}

    failed_agents = []
    missing_agents = []
    incomplete_agents = []

    for agent_id in AGENT_ORDER:

        result = agent_results.get(agent_id, {})

        if not isinstance(result, dict) or not result:

            agent_statuses[agent_id] = "MISSING"

            missing_agents.append(agent_id)

            all_missing_data.append(
                f"{agent_id} result is missing"
            )

            continue

        status = result.get("status", "UNKNOWN")

        agent_statuses[agent_id] = status

        if status in {"FAILED", "ERROR"}:

            failed_agents.append(agent_id)

            all_missing_data.append(
                f"{agent_id} execution failed"
            )

        elif status in {"SKIPPED", "REVIEW_REQUIRED"}:

            incomplete_agents.append(agent_id)

        # ----------------------------------
        # Normalize findings
        # ----------------------------------

        findings = result.get("findings", [])

        if not isinstance(findings, list):
            findings = []

            all_missing_data.append(
                f"{agent_id} findings format is invalid"
            )

        for index, finding in enumerate(
            findings,
            start=1,
        ):

            normalized = normalize_finding(
                finding,
                agent_id,
                index,
            )

            all_findings.append(normalized)

            all_evidence_refs.extend(
                normalized["evidence_refs"]
            )

        # ----------------------------------
        # Collect evidence references
        # ----------------------------------

        all_evidence_refs.extend(
            normalize_evidence_refs(
                result.get("evidence_refs", [])
            )
        )

        # ----------------------------------
        # Collect missing data
        # ----------------------------------

        missing_data = result.get(
            "missing_data", []
        )

        if isinstance(missing_data, str):
            missing_data = [missing_data]

        if isinstance(missing_data, list):
            all_missing_data.extend(
                str(item)
                for item in missing_data
                if item
            )

        # ----------------------------------
        # Collect reason codes
        # ----------------------------------

        reason_codes = result.get(
            "reason_codes", []
        )

        if isinstance(reason_codes, str):
            reason_codes = [reason_codes]

        if isinstance(reason_codes, list):
            all_reason_codes.extend(
                str(code)
                for code in reason_codes
                if code
            )

    # ======================================
    # REMOVE DUPLICATES
    # ======================================

    evidence_refs = list(dict.fromkeys(
        ref
        for ref in all_evidence_refs
        if ref
    ))

    missing_data = list(dict.fromkeys(
        item
        for item in all_missing_data
        if item
    ))

    reason_codes = list(dict.fromkeys(
        code
        for code in all_reason_codes
        if code
    ))

    # ======================================
    # AGGREGATION STATUS
    # ======================================

    if failed_agents:
        aggregation_status = "PARTIAL_FAILURE"

    elif missing_agents or incomplete_agents or missing_data:
        aggregation_status = "PARTIAL"

    else:
        aggregation_status = "COMPLETED"

    return {
        "agent_statuses": agent_statuses,

        "failed_agents": failed_agents,

        "missing_agents": missing_agents,

        "incomplete_agents": incomplete_agents,

        "findings": all_findings,

        "evidence_refs": evidence_refs,

        "missing_data": missing_data,

        "reason_codes": reason_codes,

        "finding_count": len(all_findings),

        "evidence_count": len(evidence_refs),

        "aggregation_status": aggregation_status,
    }
