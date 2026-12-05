
import pytest

from backend.domain.schemas.agent_contract import (
    AgentInput,
    AgentOutput,
)


# ============================================================
# COMMON TEST DATA
# ============================================================

def make_agent_input(context=None):
    return AgentInput(
        workflow_id="WF-TEST-001",
        case_id="CASE-TEST-001",
        tenant_id="TEST",
        jurisdiction="IN",
        product_scope=["01234567890128"],
        context=context or {},
    )


def validate_agent_output(result):
    assert isinstance(result, dict)

    output = AgentOutput.model_validate(result)

    assert output.status
    assert isinstance(output.findings, list)
    assert isinstance(output.evidence_refs, list)
    assert isinstance(output.reason_codes, list)

    return output


# ============================================================
# A01 - INTAKE & VALIDATION
# ============================================================

def test_a01_missing_epcis_event():

    from backend.agents import intake_validator

    result = intake_validator.run(
        make_agent_input().model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "REVIEW_REQUIRED"
    assert "EPCIS_EVENT_MISSING" in output.reason_codes


def test_a01_invalid_epcis_event():

    from backend.agents import intake_validator

    payload = make_agent_input(
        context={
            "epcis_event": {
                "event_id": "EVENT-001",
            }
        }
    )

    result = intake_validator.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "REVIEW_REQUIRED"
    assert "SCHEMA_VALIDATION_FAILED" in output.reason_codes


def test_a01_valid_epcis_event():

    from backend.agents import intake_validator

    payload = make_agent_input(
        context={
            "epcis_event": {
                "event_id": "EVENT-001",
                "event_type": "ObjectEvent",
                "gtin": "01234567890128",
                "serial_number": "SERIAL-001",
                "batch_number": "BATCH-001",
                "expiry_date": "2099-12-31",
                "event_time": "2026-01-01T10:00:00Z",
                "location": "WAREHOUSE-001",
            }
        }
    )

    result = intake_validator.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "COMPLETED"
    assert output.details["validation_status"] == "VALIDATED"


# ============================================================
# A02 - PRODUCT IDENTITY
# ============================================================

def test_a02_missing_product_identity():

    from backend.agents import a02_adapter

    result = a02_adapter.run(
        make_agent_input().model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "REVIEW_REQUIRED"

    assert (
        "IDENTITY_INPUT_INCOMPLETE"
        in output.reason_codes
    )


def test_a02_successful_identity(monkeypatch):

    from backend.agents import a02_adapter

    class DummySession:
        def close(self):
            pass

    monkeypatch.setattr(
        a02_adapter,
        "SessionLocal",
        lambda: DummySession(),
    )

    def fake_identify_product(event, db):

        assert event["gtin"] == "01234567890128"
        assert event["serial_number"] == "SERIAL-001"

        return {
            "status": "IDENTITY_RESOLVED",
            "product_name": "Test Medicine",
            "gtin": event["gtin"],
            "serial_number": event["serial_number"],
            "findings": [],
            "reason_codes": [],
        }

    monkeypatch.setattr(
        a02_adapter,
        "identify_product",
        fake_identify_product,
    )

    payload = make_agent_input(
        context={
            "product_data": {
                "gtin": "01234567890128",
                "serial_number": "SERIAL-001",
                "batch_number": "BATCH-001",
                "expiry_date": "2099-12-31",
            }
        }
    )

    result = a02_adapter.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "COMPLETED"
    assert output.confidence == 0.95


def test_a02_identity_service_failure(monkeypatch):

    from backend.agents import a02_adapter

    class DummySession:
        def close(self):
            pass

    monkeypatch.setattr(
        a02_adapter,
        "SessionLocal",
        lambda: DummySession(),
    )

    def failing_identity(event, db):
        raise RuntimeError("Simulated identity failure")

    monkeypatch.setattr(
        a02_adapter,
        "identify_product",
        failing_identity,
    )

    payload = make_agent_input(
        context={
            "product_data": {
                "gtin": "01234567890128",
                "serial_number": "SERIAL-001",
                "batch_number": "BATCH-001",
                "expiry_date": "2099-12-31",
            }
        }
    )

    result = a02_adapter.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "FAILED"
    assert "IDENTITY_AGENT_ERROR" in output.reason_codes


# ============================================================
# A03 - TRACEABILITY
# ============================================================

def test_a03_skips_when_identity_not_resolved():

    from backend.agents import a03_adapter

    payload = make_agent_input(
        context={
            "identity_result": {
                "status": "REVIEW_REQUIRED",
                "reason_codes": ["UNKNOWN_PRODUCT"],
            }
        }
    )

    result = a03_adapter.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "SKIPPED"

    assert (
        "IDENTITY_NOT_RESOLVED"
        in output.reason_codes
    )


def test_a03_rejects_invalid_context():

    from backend.agents import a03_adapter

    with pytest.raises(ValueError):
        a03_adapter.run({
            "workflow_id": "WF-001",
            "context": "invalid-context",
        })


# ============================================================
# A04 - COUNTERFEIT INTELLIGENCE
# ============================================================

def test_a04_basic_risk_assessment():

    from backend.agents import counterfeit_agent

    payload = make_agent_input(
        context={
            "identity_result": {
                "status": "IDENTITY_RESOLVED",
                "details": {
                    "identity_result": {
                        "status": "IDENTITY_RESOLVED",
                        "serial_number": "SERIAL-001",
                        "gtin": "01234567890128",
                    }
                },
            },
            "trace_result": {
                "status": "COMPLETED",
                "details": {
                    "traceability_result": {
                        "status": "TRACE_COMPLETED",
                        "missing_steps": [],
                        "evidence_refs": [],
                    }
                },
            },
            "normalized_events": [],
        }
    )

    result = counterfeit_agent.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "COMPLETED"

    assert (
        output.details["agent"]
        == "A04_COUNTERFEIT_INTELLIGENCE"
    )

    assert output.details["risk_level"] == "LOW"


def test_a04_detects_duplicate_commissioning():

    from backend.agents import counterfeit_agent

    payload = make_agent_input(
        context={
            "identity_result": {
                "status": "IDENTITY_RESOLVED",
                "details": {
                    "identity_result": {
                        "status": "IDENTITY_RESOLVED",
                        "serial_number": "SERIAL-001",
                    }
                },
            },
            "normalized_events": [
                {
                    "event_id": "EVENT-001",
                    "event_time_utc": "2026-01-01T10:00:00Z",
                    "biz_step": "COMMISSIONING",
                    "epc_list": ["SERIAL-001"],
                },
                {
                    "event_id": "EVENT-002",
                    "event_time_utc": "2026-01-01T11:00:00Z",
                    "biz_step": "COMMISSIONING",
                    "epc_list": ["SERIAL-001"],
                },
            ],
        }
    )

    result = counterfeit_agent.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "COMPLETED"

    assert (
        "DUPLICATE_COMMISSIONING"
        in output.reason_codes
    )


# ============================================================
# A05 - COLD CHAIN & LOGISTICS
# ============================================================

def test_a05_missing_product_profile():

    from backend.agents import cold_chain_agent

    payload = make_agent_input(
        context={
            "shipment_id": "SHIP-001",
            "product_gtin": "01234567890128",
            "shipment_data": {
                "shipment_id": "SHIP-001",
                "gtin": "01234567890128",
            },
            "sensor_readings": [],
            "product_profiles": {},
        }
    )

    result = cold_chain_agent.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "COMPLETED"

    assert (
        output.details["assessment_status"]
        == "PROFILE_UNAVAILABLE"
    )

    assert (
        "APPROVED_PRODUCT_PROFILE_MISSING"
        in output.missing_data
    )


def test_a05_valid_temperature_readings():

    from backend.agents import cold_chain_agent

    payload = make_agent_input(
        context={
            "shipment_id": "SHIP-001",
            "product_gtin": "01234567890128",
            "shipment_data": {
                "shipment_id": "SHIP-001",
                "gtin": "01234567890128",
            },
            "product_profile": {
                "approved": True,
                "min_temperature": 2,
                "max_temperature": 8,
                "profile_version": "v1",
            },
            "sensor_readings": [
                {
                    "shipment_id": "SHIP-001",
                    "gtin": "01234567890128",
                    "observation_id": "SENSOR-001",
                    "timestamp": "2026-01-01T10:00:00Z",
                    "temperature": 5.0,
                    "temperature_unit": "C",
                    "calibration_valid": True,
                    "device_verified": True,
                },
                {
                    "shipment_id": "SHIP-001",
                    "gtin": "01234567890128",
                    "observation_id": "SENSOR-002",
                    "timestamp": "2026-01-01T10:05:00Z",
                    "temperature": 6.0,
                    "temperature_unit": "C",
                    "calibration_valid": True,
                    "device_verified": True,
                },
            ],
        }
    )

    result = cold_chain_agent.run(
        payload.model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "COMPLETED"

    assert (
        output.details["assessment_status"]
        == "NO_EXCURSION_DETECTED"
    )

    assert len(output.evidence_refs) == 2


# ============================================================
# A06 - REGULATORY & QUALITY EVIDENCE
# ============================================================

def test_a06_missing_regulatory_inputs():

    from backend.agents import regulatory_agent

    result = regulatory_agent.run(
        make_agent_input().model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "REVIEW_REQUIRED"

    assert (
        "REGULATORY_INPUT_INCOMPLETE"
        in output.reason_codes
    )

    assert "PRODUCT_GTIN" in output.missing_data
    assert "AS_OF_DATE" in output.missing_data

    assert "JURISDICTION" not in output.missing_data
# ============================================================
# A07 - INVESTIGATION & REPORTING
# ============================================================

def test_a07_successful_investigation_report(monkeypatch):

    from backend.agents import a07_adapter

    class DummyInvestigationAgent:

        def generate_investigation_report(
            self,
            **kwargs,
        ):
            assert kwargs["workflow_id"] == "WF-TEST-001"

            return {
                "findings": [
                    {
                        "description": "Investigation finding",
                        "severity": "WARNING",
                        "evidence_refs": ["EVENT-001"],
                    }
                ],
                "evidence_refs": [
                    "EVENT-001",
                    {
                        "document_id": "SOP-001",
                        "version": "1.0",
                        "page_number": 4,
                    },
                ],
                "missing_data": [],
                "confidence": 0.85,
            }

    monkeypatch.setattr(
        a07_adapter,
        "agent",
        DummyInvestigationAgent(),
    )

    result = a07_adapter.run(
        make_agent_input().model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "COMPLETED"
    assert len(output.findings) == 1

    assert (
        "SOP-001:v1.0:page:4"
        in output.evidence_refs
    )


def test_a07_handles_report_generation_failure(monkeypatch):

    from backend.agents import a07_adapter

    class FailingInvestigationAgent:

        def generate_investigation_report(self, **kwargs):
            raise RuntimeError("Simulated report failure")

    monkeypatch.setattr(
        a07_adapter,
        "agent",
        FailingInvestigationAgent(),
    )

    result = a07_adapter.run(
        make_agent_input().model_dump()
    )

    output = validate_agent_output(result)

    assert output.status == "FAILED"

    assert (
        "INVESTIGATION_REPORT_GENERATION_FAILED"
        in output.reason_codes
    )


# ============================================================
# FINAL REGISTRY CONTRACT CHECK
# ============================================================

def test_all_seven_agents_are_registered():

    from backend.agents.agent_registry import (
        AGENT_MODULES,
    )

    expected_agents = {
        "A01",
        "A02",
        "A03",
        "A04",
        "A05",
        "A06",
        "A07",
    }

    assert set(AGENT_MODULES.keys()) == expected_agents


def test_langgraph_parallel_agent_execution(monkeypatch):

    from langgraph.checkpoint.memory import MemorySaver

    from backend.orchestration.graph import build_pharma_graph
    from backend.agents.agent_registry import agent_registry
    from backend.domain.schemas.agent_contract import AgentOutput

    def fake_agent(payload):
        return AgentOutput(
            status="COMPLETED",
            findings=[],
            evidence_refs=[],
            missing_data=[],
            confidence=0.95,
            reason_codes=[],
            details={"test": True},
        )

    for agent_id in (
        "A01", "A02", "A03", "A04",
        "A05", "A06", "A07",
    ):
        monkeypatch.setitem(
            agent_registry.functions,
            agent_id,
            fake_agent,
        )

    graph = build_pharma_graph(MemorySaver())

    initial_state = {
        "workflow_id": "WF-GRAPH-TEST",
        "case_id": "CASE-GRAPH-TEST",
        "tenant_id": "TEST",
        "jurisdiction": "IN",
        "product_gtin": "01234567890128",
        "serial_number": "SERIAL-TEST-001",
        "request": {},
        "epcis_event": {},
        "raw_events": [],
        "normalized_events": [],
        "evidence_refs": [],
        "audit_refs": [],
        "errors": [],
    }

    config = {
        "configurable": {
            "thread_id": "WF-GRAPH-TEST",
        }
    }

    result = graph.invoke(
        initial_state,
        config=config,
    )

    assert result["risk_result"]["status"] == "COMPLETED"
    assert result["cold_chain_result"]["status"] == "COMPLETED"
    assert result["regulatory_result"]["status"] == "COMPLETED"
    assert result["investigation_report"]["status"] == "COMPLETED"

    assert result["status"] == "REVIEW_REQUIRED"

