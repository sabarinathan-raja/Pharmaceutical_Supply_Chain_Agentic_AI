
from datetime import date, datetime
from typing import Any

from backend.domain.schemas.agent_contract import (
    AgentOutput,
    AgentFinding,
)
from backend.rag.pipeline import RAGPipeline


_regulatory_pipeline: RAGPipeline | None = None


def _get_regulatory_agent() -> RAGPipeline:
    """Create the RAG pipeline once and reuse it."""
    global _regulatory_pipeline

    if _regulatory_pipeline is None:
        _regulatory_pipeline = RAGPipeline()

    return _regulatory_pipeline


def _extract_details(result: Any) -> dict:
    if not isinstance(result, dict):
        return {}

    details = result.get("details", {})

    if not isinstance(details, dict):
        details = {}

    nested = details.get("identity_result")

    if isinstance(nested, dict):
        return nested

    return {
        **details,
        **{
            key: value
            for key, value in result.items()
            if key != "details"
        },
    }


def _build_regulatory_query(context: dict) -> str:
    identity = _extract_details(
        context.get("identity_result", {})
    )

    trace = _extract_details(
        context.get("trace_result", {})
    )

    risk = _extract_details(
        context.get("risk_result", {})
    )

    cold_chain = _extract_details(
        context.get("cold_chain_result", {})
    )

    assessment = cold_chain.get("assessment", {})

    if not isinstance(assessment, dict):
        assessment = {}

    risk_details = risk.get("details", {})

    if not isinstance(risk_details, dict):
        risk_details = {}

    risk_level = (
        risk.get("risk_level")
        or risk_details.get("risk_level")
        or "Not available"
    )

    cold_chain_status = (
        assessment.get("status")
        or cold_chain.get("assessment_status")
        or "Not available"
    )

    return " ".join([
        "Pharmaceutical regulatory quality evidence review.",
        f"Product: {identity.get('product_name', '')}.",
        f"GTIN: {identity.get('gtin', '')}.",
        f"Batch: {identity.get('batch_number', '')}.",
        f"Identity status: {identity.get('status', '')}.",
        f"Traceability status: {trace.get('status', '')}.",
        f"Risk level: {risk_level}.",
        f"Cold chain status: {cold_chain_status}.",
        "Find approved regulatory requirements, quality "
        "procedures, traceability requirements and evidence.",
    ])


def _failure_output(
    reason_code: str,
    message: str,
) -> dict:
    return AgentOutput(
        status="FAILED",
        reason_codes=[reason_code],
        confidence=None,
        details={
            "agent": "A06_REGULATORY_EVIDENCE",
            "error": message,
            "human_review_required": True,
        },
    ).model_dump()


def run(payload: dict) -> dict:
    """
    A06 - Regulatory and Quality Evidence Agent.

    Uses the shared RAG pipeline for approved regulatory
    evidence retrieval and citation generation.
    """

    if not isinstance(payload, dict):
        raise ValueError("A06 payload must be a dictionary")

    context = payload.get("context", {})

    if not isinstance(context, dict):
        context = {}

    jurisdiction = (
        context.get("jurisdiction")
        or payload.get("jurisdiction")
    )

    identity = _extract_details(
        context.get("identity_result", {})
    )

    product_gtin = (
        context.get("product_gtin")
        or identity.get("gtin")
    )

    request = context.get("request", {})

    if not isinstance(request, dict):
        request = {}

    as_of_value = (
        context.get("as_of_date")
        or request.get("as_of_date")
    )

    missing_data = []

    if not jurisdiction:
        missing_data.append("JURISDICTION")

    if not product_gtin:
        missing_data.append("PRODUCT_GTIN")

    if not as_of_value:
        missing_data.append("AS_OF_DATE")

    if missing_data:
        return AgentOutput(
            status="REVIEW_REQUIRED",
            missing_data=missing_data,
            reason_codes=["REGULATORY_INPUT_INCOMPLETE"],
            confidence=None,
            details={
                "agent": "A06_REGULATORY_EVIDENCE",
                "message": (
                    "Jurisdiction, product GTIN and "
                    "as-of date are required."
                ),
            },
        ).model_dump()

    try:
        if isinstance(as_of_value, datetime):
            as_of_date = as_of_value.date()
        elif isinstance(as_of_value, date):
            as_of_date = as_of_value
        else:
            as_of_date = date.fromisoformat(
                str(as_of_value)
            )

    except (ValueError, TypeError):
        return AgentOutput(
            status="REVIEW_REQUIRED",
            missing_data=["VALID_AS_OF_DATE"],
            reason_codes=["INVALID_AS_OF_DATE"],
            details={
                "agent": "A06_REGULATORY_EVIDENCE",
                "provided_as_of_date": str(as_of_value),
            },
        ).model_dump()

    query = _build_regulatory_query(context)

    try:
        agent = _get_regulatory_agent()

        assessment = agent.query(
            query=query,
            jurisdiction=str(jurisdiction),
            product_gtin=str(product_gtin),
            as_of_date=as_of_date,
        )

        if not isinstance(assessment, dict):
            return _failure_output(
                "INVALID_RAG_RESPONSE",
                "RAG pipeline returned an invalid response.",
            )

        assessment_status = assessment.get("status")

        if assessment_status == "VALIDATION_FAILED":
            return AgentOutput(
                status="REVIEW_REQUIRED",
                missing_data=[
                    "RAG_CITATION_VALIDATION_FAILED"
                ],
                reason_codes=[
                    "REGULATORY_CITATION_VALIDATION_FAILED"
                ],
                details={
                    "agent": "A06_REGULATORY_EVIDENCE",
                    "assessment": assessment,
                    "human_review_required": True,
                },
            ).model_dump()

        raw_findings = assessment.get("findings", [])

        if not isinstance(raw_findings, list):
            return _failure_output(
                "INVALID_RAG_FINDINGS",
                "RAG findings must be a list.",
            )

        findings = []
        evidence_refs = []

        for index, item in enumerate(raw_findings, start=1):
            if not isinstance(item, dict):
                continue

            document_id = item.get("document_id", "UNKNOWN")
            version = item.get("version", "UNKNOWN")
            page = item.get("page_number", "UNKNOWN")

            evidence_ref = (
                f"{document_id}:v{version}:page:{page}"
            )

            evidence_refs.append(evidence_ref)

            supporting_text = item.get(
                "supporting_text",
                "",
            )

            findings.append(
                AgentFinding(
                    finding_id=f"A06-F-{index:04d}",
                    category="REGULATORY_EVIDENCE",
                    description=(
                        f"Source: {document_id}, "
                        f"Version: {version}, Page: {page}. "
                        f"{supporting_text}"
                    ),
                    severity="INFO",
                    source_agent="A06",
                    evidence_refs=[evidence_ref],
                    reason_code="APPROVED_EVIDENCE_RETRIEVED",
                    uncertainty=(
                        "Retrieved evidence requires "
                        "QA/Regulatory applicability review."
                    ),
                )
            )

        for citation in assessment.get("citations", []):
            if not isinstance(citation, dict):
                continue

            document_id = citation.get("document_id")
            version = citation.get("version")
            page = citation.get("page_number")

            if document_id and version and page:
                evidence_refs.append(
                    f"{document_id}:v{version}:page:{page}"
                )

        evidence_refs = list(dict.fromkeys(evidence_refs))

        evidence_not_found = assessment_status in {
            "EVIDENCE_NOT_FOUND",
            "INSUFFICIENT_EVIDENCE",
        }

        if evidence_not_found:
            missing_data.append(
                "APPLICABLE_APPROVED_REGULATORY_EVIDENCE"
            )

        reason_codes = (
            ["REGULATORY_EVIDENCE_NOT_FOUND"]
            if evidence_not_found
            else ["REGULATORY_EVIDENCE_RETRIEVED"]
        )

        return AgentOutput(
            status="COMPLETED",
            findings=findings,
            evidence_refs=evidence_refs,
            missing_data=missing_data,
            confidence=None,
            reason_codes=reason_codes,
            model_version="hybrid-rag-bm25-qdrant-v2",
            details={
                "agent": "A06_REGULATORY_EVIDENCE",
                "assessment_status": assessment_status,
                "jurisdiction": jurisdiction,
                "product_gtin": product_gtin,
                "as_of_date": as_of_date.isoformat(),
                "query": query,
                "answer": assessment.get("answer"),
                "citations": assessment.get("citations", []),
                "validation": assessment.get("validation", {}),
                "applicability_caveats": assessment.get(
                    "applicability_caveats", []
                ),
                "human_review_required": True,
            },
        ).model_dump()

    except Exception as exc:
        return _failure_output(
            "REGULATORY_AGENT_ERROR",
            str(exc),
        )
