
import pytest

from pydantic import ValidationError

from backend.domain.schemas.agent_contract import (
    AgentFinding,
    AgentInput,
    AgentOutput,
)


def test_agent_finding_valid():

    finding = AgentFinding(
        finding_id="A02-F-0001",
        category="PRODUCT_IDENTITY",
        description="Product identity requires review.",
        severity="WARNING",
        source_agent="A02",
        evidence_refs=["EPCIS-EVENT-001"],
        reason_code="UNKNOWN_BATCH",
        uncertainty="Batch information needs verification.",
    )

    assert finding.source_agent == "A02"
    assert finding.reason_code == "UNKNOWN_BATCH"


def test_agent_input_valid():

    agent_input = AgentInput(
        workflow_id="WF-001",
        case_id="CASE-001",
        tenant_id="DEFAULT",
        jurisdiction="IN",
        product_scope=["GTIN-001"],
        context={
            "product_gtin": "GTIN-001"
        },
    )

    assert agent_input.workflow_id == "WF-001"
    assert agent_input.jurisdiction == "IN"


def test_agent_output_valid():

    output = AgentOutput(
        status="COMPLETED",
        findings=[],
        evidence_refs=["EPCIS-EVENT-001"],
        confidence=0.95,
        reason_codes=[],
        details={
            "agent": "A02_PRODUCT_IDENTITY"
        },
    )

    assert output.status == "COMPLETED"
    assert output.confidence == 0.95


def test_agent_finding_accepts_string_uncertainty():

    finding = AgentFinding(
        finding_id="A03-F-0001",
        category="TRACEABILITY",
        description="Trace sequence requires review.",
        source_agent="A03",
        uncertainty="Source evidence needs verification.",
    )

    assert isinstance(finding.uncertainty, str)


def test_agent_finding_rejects_numeric_uncertainty():

    with pytest.raises(ValidationError):
        AgentFinding(
            finding_id="A03-F-0002",
            category="TRACEABILITY",
            description="Test finding.",
            source_agent="A03",
            uncertainty=0.5,
        )
