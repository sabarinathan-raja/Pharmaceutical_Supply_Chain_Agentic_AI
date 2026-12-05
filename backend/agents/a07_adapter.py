
from typing import Any

from backend.agents.investigation_agent import (
    InvestigationAgent,
)

from backend.domain.schemas.agent_contract import (
    AgentOutput,
    AgentFinding,
)


# ==========================================
# A07 - INVESTIGATION AGENT
# ==========================================

agent = InvestigationAgent()


def normalize_findings(raw_findings: list) -> list:
    """
    Convert InvestigationAgent findings into
    AgentFinding-compatible dictionaries.
    """

    findings = []

    for index, item in enumerate(
        raw_findings,
        start=1,
    ):

        if isinstance(item, AgentFinding):
            findings.append(item.model_dump())
            continue

        if isinstance(item, str):
            item = {
                "description": item
            }

        if not isinstance(item, dict):
            item = {
                "description": str(item)
            }

        findings.append({
            "finding_id": item.get(
                "finding_id",
                f"A07-F-{index:04d}",
            ),
            "category": item.get(
                "category",
                "INVESTIGATION",
            ),
            "description": item.get(
                "description",
                str(item),
            ),
            "severity": item.get(
                "severity",
                "INFO",
            ),
            "source_agent": item.get(
                "source_agent",
                "A07",
            ),
            "evidence_refs": [
                str(ref)
                for ref in item.get(
                    "evidence_refs", []
                )
                if ref
            ],
            "reason_code": item.get(
                "reason_code"
            ),
            "uncertainty": item.get(
                "uncertainty"
            ),
        })

    return findings


def normalize_evidence_refs(raw_refs: list) -> list:
    """
    Convert evidence references into strings.
    """

    evidence_refs = []

    for ref in raw_refs:

        if ref is None:
            continue

        if isinstance(ref, dict):
            document_id = ref.get("document_id")
            version = ref.get("version")
            page = ref.get("page_number")

            if document_id:
                normalized = (
                    f"{document_id}:v{version}:page:{page}"
                )
            else:
                normalized = str(ref)

        else:
            normalized = str(ref)

        evidence_refs.append(normalized)

    return list(dict.fromkeys(evidence_refs))


def run(payload: dict) -> dict:
    """
    A07 - Investigation and Reporting Agent.

    Receives AgentInput from AgentRegistry.
    Generates an investigation report and converts
    it into the standard AgentOutput contract.
    """

    if not isinstance(payload, dict):
        raise ValueError(
            "A07 payload must be a dictionary"
        )

    context = payload.get("context", {})

    if not isinstance(context, dict):
        context = {}

    product_scope = payload.get(
        "product_scope", []
    )

    default_gtin = (
        product_scope[0]
        if product_scope
        else None
    )

    product_data = context.get(
        "product_data",
        {
            "gtin": default_gtin,
            "serial_number": None,
        },
    )

    if not isinstance(product_data, dict):
        product_data = {
            "gtin": default_gtin,
            "serial_number": None,
        }

    try:

        report = agent.generate_investigation_report(
            workflow_id=payload["workflow_id"],

            product_data=product_data,

            identity_result=context.get(
                "identity_result", {}
            ),

            trace_result=context.get(
                "trace_result", {}
            ),

            risk_result=context.get(
                "risk_result", {}
            ),

            cold_chain_result=context.get(
                "cold_chain_result", {}
            ),

            regulatory_result=context.get(
                "regulatory_result", {}
            ),
        )

        if not isinstance(report, dict):
            raise TypeError(
                "InvestigationAgent must return a dictionary"
            )

        findings = normalize_findings(
            report.get("findings", [])
        )

        evidence_refs = normalize_evidence_refs(
            report.get("evidence_refs", [])
        )

        missing_data = list(
            dict.fromkeys(
                str(item)
                for item in report.get(
                    "missing_data", []
                )
                if item
            )
        )

        return AgentOutput(
            status="COMPLETED",
            findings=findings,
            evidence_refs=evidence_refs,
            missing_data=missing_data,
            reason_codes=[],
            confidence=report.get("confidence"),
            tool_trace_ids=[],
            model_version="deterministic",
            prompt_version="not_applicable",
            details={
                "agent": "A07_INVESTIGATION_REPORTING",
                "report": report,
            },
        ).model_dump()

    except Exception as exc:

        return AgentOutput(
            status="FAILED",
            reason_codes=[
                "INVESTIGATION_REPORT_GENERATION_FAILED"
            ],
            confidence=None,
            details={
                "agent": "A07_INVESTIGATION_REPORTING",
                "error": str(exc),
            },
        ).model_dump()
