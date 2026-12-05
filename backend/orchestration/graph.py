
from datetime import datetime, timezone

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt

from backend.orchestration.state import PharmaWorkflowState
from backend.agents.agent_registry import agent_registry
from backend.domain.schemas.agent_contract import AgentInput
from backend.domain.services.evidence_aggregator import (
    aggregate_agent_outputs,
)
from backend.database.connection import SessionLocal
from backend.domain.services.normalizer import normalize_epcis_event
from backend.domain.services.audit_service import (
    record_human_review_decision,
)


# ==================================================
# COMMON AGENT EXECUTION
# ==================================================

def run_agent(
    agent_id: str,
    state: PharmaWorkflowState,
    context: dict,
):
    agent_input = AgentInput(
        workflow_id=state["workflow_id"],
        case_id=state["case_id"],
        tenant_id=state.get("tenant_id", "DEFAULT"),
        jurisdiction=state.get("jurisdiction", "IN"),
        product_scope=[state.get("product_gtin", "")],
        evidence_refs=state.get("evidence_refs", []),
        policy_version=state.get("policy_version", "v1"),
        context=context,
    )

    result = agent_registry.execute(agent_id, agent_input)
    return result.model_dump()


# ==================================================
# A01 - INTAKE AND VALIDATION
# ==================================================

def a01_node(state: PharmaWorkflowState):
    result = run_agent(
        "A01",
        state,
        {
            "request": state.get("request", {}),
            "epcis_event": state.get("epcis_event", {}),
        },
    )

    return {
        "intake_result": result,
        "status": result["status"],
        "current_agent": "A01",
    }


# ==================================================
# EPCIS NORMALIZER
# ==================================================

def normalizer_node(state: PharmaWorkflowState) -> dict:
    raw_events = state.get("raw_events") or []

    if not raw_events and state.get("epcis_event"):
        raw_events = [state["epcis_event"]]

    normalized_events = []
    failed_events = []

    for index, raw_event in enumerate(raw_events):
        try:
            normalized_event = normalize_epcis_event(raw_event)
            normalized_events.append(normalized_event)

        except Exception as exc:
            failed_events.append({
                "event_index": index,
                "event_id": (
                    raw_event.get("eventID")
                    if isinstance(raw_event, dict)
                    else None
                ),
                "error": str(exc),
            })

    total_events = len(raw_events)
    successful_events = len(normalized_events)
    failed_count = len(failed_events)

    if failed_count == 0 and successful_events > 0:
        normalization_status = "SUCCESS"
    elif successful_events > 0 and failed_count > 0:
        normalization_status = "PARTIAL_SUCCESS"
    else:
        normalization_status = "FAILED"

    result = {
        "normalized_events": normalized_events,
        "normalization_result": {
            "status": normalization_status,
            "total_events": total_events,
            "successful_events": successful_events,
            "failed_events": failed_count,
            "failures": failed_events,
        },
        "workflow_stage": "NORMALIZATION",
        "status": (
            "NORMALIZED"
            if successful_events > 0
            else "REVIEW_REQUIRED"
        ),
    }

    if failed_events:
        result["errors"] = [
            (
                f"EPCIS event at index {item['event_index']} "
                f"normalization failed: {item['error']}"
            )
            for item in failed_events
        ]

    return result


# ==================================================
# A02 - PRODUCT IDENTITY
# ==================================================

def a02_node(state: PharmaWorkflowState):
    existing_product_data = state.get("product_data", {}) or {}

    product_data = {
        "gtin": (
            existing_product_data.get("gtin")
            or state.get("product_gtin")
        ),
        "serial_number": (
            existing_product_data.get("serial_number")
            or state.get("serial_number")
        ),
        "batch_number": existing_product_data.get("batch_number"),
        "expiry_date": existing_product_data.get("expiry_date"),
    }

    result = run_agent(
        "A02",
        state,
        {
            "intake_result": state.get("intake_result", {}),
            "normalized_events": state.get("normalized_events", []),
            "product_gtin": product_data["gtin"],
            "serial_number": product_data["serial_number"],
            "batch_number": product_data["batch_number"],
            "expiry_date": product_data["expiry_date"],
            "product_data": product_data,
        },
    )

    return {
        "identity_result": result,
        "product_data": product_data,
        "current_agent": "A02",
    }


# ==================================================
# A03 - TRACEABILITY
# ==================================================

def a03_node(state: PharmaWorkflowState):
    identity_result = state.get("identity_result", {})
    product_data = state.get("product_data", {})

    result = run_agent(
        "A03",
        state,
        {
            "identity_result": identity_result,
            "product_data": product_data,
            "product_gtin": (
                product_data.get("gtin")
                or state.get("product_gtin")
            ),
            "serial_number": (
                product_data.get("serial_number")
                or state.get("serial_number")
            ),
            "normalized_events": state.get("normalized_events", []),
        },
    )

    return {
        "trace_result": result,
        "current_agent": "A03",
        "workflow_stage": "TRACEABILITY_COMPLETED",
    }


# ==================================================
# PARALLEL START
# ==================================================

def parallel_start_node(state: PharmaWorkflowState):
    return {
        "current_agent": "PARALLEL_ANALYSIS",
        "workflow_stage": "RISK_AND_COLD_CHAIN_ANALYSIS",
    }


# ==================================================
# A04 - COUNTERFEIT INTELLIGENCE
# ==================================================

def a04_node(state: PharmaWorkflowState):
    result = run_agent(
        "A04",
        state,
        {
            "identity_result": state.get("identity_result", {}),
            "trace_result": state.get("trace_result", {}),
            "normalized_events": state.get("normalized_events", []),
            "serial_number": state.get("serial_number"),
            "aggregation_checks": state.get("aggregation_checks", []),
            "route_checks": state.get("route_checks", []),
        },
    )

    # Do not update shared current_agent here.
    # A04 and A05 execute in the same parallel step.
    return {
        "risk_result": result,
        "risk_summary": result.get("details", {}),
    }


# ==================================================
# A05 - COLD CHAIN AND LOGISTICS
# ==================================================

def a05_node(state: PharmaWorkflowState):
    product_data = state.get("product_data", {}) or {}

    result = run_agent(
        "A05",
        state,
        {
            "shipment_id": state.get("shipment_id"),
            "shipment_data": state.get("shipment_data", {}),
            "sensor_readings": state.get("sensor_readings", []),
            "product_gtin": (
                product_data.get("gtin")
                or state.get("product_gtin")
            ),
            "product_data": product_data,
            "product_profiles": state.get("product_profiles", {}),
            "product_profile": state.get("product_profile"),
        },
    )

    # Do not update shared current_agent here.
    # A04 and A05 execute in the same parallel step.
    return {
        "cold_chain_result": result,
        "workflow_stage": "COLD_CHAIN_ASSESSED",
    }


# ==================================================
# A06 - REGULATORY AND QUALITY EVIDENCE
# ==================================================

def a06_node(state: PharmaWorkflowState):
    request = state.get("request", {}) or {}

    result = run_agent(
        "A06",
        state,
        {
            "identity_result": state.get("identity_result", {}),
            "trace_result": state.get("trace_result", {}),
            "risk_result": state.get("risk_result", {}),
            "cold_chain_result": state.get("cold_chain_result", {}),
            "jurisdiction": state.get("jurisdiction", "IN"),
            "product_gtin": (
                state.get("product_data", {}).get("gtin")
                or state.get("product_gtin")
            ),
            "as_of_date": (
                state.get("as_of_date")
                or request.get("as_of_date")
            ),
            "request": request,
        },
    )

    return {
        "regulatory_result": result,
        "current_agent": "A06",
        "workflow_stage": "REGULATORY_EVIDENCE_RETRIEVED",
    }


# ==================================================
# A07 - INVESTIGATION AND REPORTING
# ==================================================

def a07_node(state: PharmaWorkflowState):
    agent_results = {
        "A02": state.get("identity_result", {}),
        "A03": state.get("trace_result", {}),
        "A04": state.get("risk_result", {}),
        "A05": state.get("cold_chain_result", {}),
        "A06": state.get("regulatory_result", {}),
    }

    aggregated = aggregate_agent_outputs(agent_results)

    context = {
        "product_data": state.get("product_data", {}),
        "identity_result": state.get("identity_result", {}),
        "trace_result": state.get("trace_result", {}),
        "risk_result": state.get("risk_result", {}),
        "cold_chain_result": state.get("cold_chain_result", {}),
        "regulatory_result": state.get("regulatory_result", {}),
        "evidence_aggregation": aggregated,
        "aggregation_status": aggregated["aggregation_status"],
        "failed_agents": aggregated["failed_agents"],
        "missing_agents": aggregated["missing_agents"],
        "findings": aggregated["findings"],
        "evidence_refs": aggregated["evidence_refs"],
        "missing_data": aggregated["missing_data"],
        "reason_codes": aggregated["reason_codes"],
    }

    result = run_agent("A07", state, context)

    return {
        "investigation_report": result,
        "evidence_aggregation": aggregated,
        "evidence_refs": aggregated["evidence_refs"],
        "missing_evidence": aggregated["missing_data"],
        "current_agent": "A07",
        "workflow_stage": "INVESTIGATION_REPORT_GENERATED",
    }


# ==================================================
# POLICY REVIEW
# ==================================================

def policy_node(state: PharmaWorkflowState):
    return {
        "status": "REVIEW_REQUIRED",
        "review_status": "PENDING_HUMAN_REVIEW",
        "current_agent": "POLICY",
    }


# ==================================================
# HUMAN REVIEW AND AUDIT
# ==================================================

def human_review_node(state: PharmaWorkflowState):
    available_actions = {
        "APPROVE",
        "REJECT",
        "REQUEST_EVIDENCE",
        "ESCALATE",
    }

    review = interrupt({
        "message": "Human review required",
        "workflow_id": state["workflow_id"],
        "case_id": state["case_id"],
        "investigation_report": state.get("investigation_report", {}),
        "evidence_aggregation": state.get("evidence_aggregation", {}),
        "risk_result": state.get("risk_result", {}),
        "cold_chain_result": state.get("cold_chain_result", {}),
        "regulatory_result": state.get("regulatory_result", {}),
        "available_actions": sorted(available_actions),
        "required_fields": [
            "decision",
            "reviewer_id",
            "reviewer_role",
            "reason",
        ],
    })

    if not isinstance(review, dict):
        raise ValueError(
            "Human review response must be a dictionary"
        )

    decision = str(review.get("decision", "")).strip().upper()
    reviewer_id = review.get("reviewer_id")
    reviewer_role = review.get("reviewer_role")
    reason = review.get("reason")

    if decision not in available_actions:
        raise ValueError(
            f"Invalid human review decision: {decision}"
        )

    if not reviewer_id or not str(reviewer_id).strip():
        raise ValueError("Reviewer ID is required")

    if not reviewer_role or not str(reviewer_role).strip():
        raise ValueError("Reviewer role is required")

    if not reason or not str(reason).strip():
        raise ValueError("Review reason is required")

    case_id = state.get("case_id")

    if not case_id:
        raise ValueError("Investigation case ID is required")

    decision_record = {
        "case_id": case_id,
        "workflow_id": state["workflow_id"],
        "decision": decision,
        "reviewer_id": str(reviewer_id).strip(),
        "reviewer_role": str(reviewer_role).strip(),
        "reason": str(reason).strip(),
        "comments": review.get("comments", ""),
        "requested_evidence": review.get("requested_evidence", []),
    }

    db = SessionLocal()

    try:
        audit_result = record_human_review_decision(
            db=db,
            decision_record=decision_record,
        )
        db.commit()

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()

    decision_record.update({
        "decision_id": audit_result["decision_id"],
        "audit_id": audit_result["audit_id"],
        "decision_timestamp": audit_result["timestamp"],
        "event_hash": audit_result["event_hash"],
        "audit_status": audit_result["audit_status"],
    })

    return {
        "human_decision": decision_record,
        "review_status": decision,
        "reviewer_id": decision_record["reviewer_id"],
        "reviewer_role": decision_record["reviewer_role"],
        "current_agent": "HUMAN_REVIEW",
        "workflow_stage": "HUMAN_DECISION_RECORDED",
        "audit_refs": [audit_result["audit_id"]],
    }


# ==================================================
# WORKFLOW CLOSURE
# ==================================================

def closure_node(state: PharmaWorkflowState):
    decision = state.get("review_status")

    status_map = {
        "APPROVE": "INVESTIGATION_APPROVED",
        "REJECT": "INVESTIGATION_REJECTED",
        "REQUEST_EVIDENCE": "EVIDENCE_PENDING",
        "ESCALATE": "ESCALATED",
    }

    final_status = status_map.get(decision)

    if final_status is None:
        raise ValueError(
            f"Cannot close workflow with decision: {decision}"
        )

    return {
        "status": final_status,
        "current_agent": "CLOSURE",
        "workflow_stage": "WORKFLOW_CLOSED",
    }


# ==================================================
# ROUTING FUNCTIONS
# ==================================================

def route_after_a01(state: PharmaWorkflowState):
    status = state.get("intake_result", {}).get("status")

    if status not in {"COMPLETED", "VALIDATED", "SUCCESS"}:
        return "review"

    return "normalizer"


def route_after_a02(state: PharmaWorkflowState):
    status = state.get("identity_result", {}).get("status")

    if status not in {
        "COMPLETED",
        "IDENTITY_RESOLVED",
        "SUCCESS",
    }:
        return "review"

    return "trace"


def route_after_a03(state: PharmaWorkflowState):
    trace_result = state.get("trace_result", {})

    if not isinstance(trace_result, dict):
        return "review"

    status = trace_result.get("status")

    if status in {
        "FAILED",
        "SKIPPED",
        "IDENTITY_NOT_RESOLVED",
    }:
        return "review"

    if status in {"COMPLETED", "SUCCESS"}:
        return "parallel"

    return "review"


def route_after_human_review(state: PharmaWorkflowState):
    decision = state.get("review_status")

    decision_routes = {
        "APPROVE": "approved",
        "REJECT": "rejected",
        "REQUEST_EVIDENCE": "request_evidence",
        "ESCALATE": "escalate",
    }

    route = decision_routes.get(decision)

    if route is None:
        raise ValueError(
            f"Invalid human review decision: {decision}"
        )

    return route


# ==================================================
# HUMAN DECISION HANDLERS
# ==================================================

def approved_node(state: PharmaWorkflowState):
    return {
        "status": "INVESTIGATION_APPROVED",
        "review_status": "APPROVE",
        "current_agent": "APPROVED",
        "workflow_stage": "INVESTIGATION_APPROVED",
    }


def rejected_node(state: PharmaWorkflowState):
    return {
        "status": "INVESTIGATION_REJECTED",
        "review_status": "REJECT",
        "current_agent": "REJECTED",
        "workflow_stage": "INVESTIGATION_REJECTED",
    }


def request_evidence_node(state: PharmaWorkflowState):
    decision = state.get("human_decision", {})

    return {
        "status": "EVIDENCE_PENDING",
        "review_status": "REQUEST_EVIDENCE",
        "missing_evidence": decision.get("requested_evidence", []),
        "current_agent": "EVIDENCE_REQUEST",
        "workflow_stage": "ADDITIONAL_EVIDENCE_REQUIRED",
    }


def escalation_node(state: PharmaWorkflowState):
    return {
        "status": "ESCALATED",
        "review_status": "ESCALATE",
        "current_agent": "ESCALATION",
        "workflow_stage": "SENIOR_REVIEW_REQUIRED",
    }


# ==================================================
# BUILD PHARMACEUTICAL WORKFLOW GRAPH
# ==================================================

def build_pharma_graph(checkpointer):
    graph = StateGraph(PharmaWorkflowState)

    graph.add_node("a01", a01_node)
    graph.add_node("normalizer", normalizer_node)
    graph.add_node("a02", a02_node)
    graph.add_node("a03", a03_node)
    graph.add_node("parallel_start", parallel_start_node)
    graph.add_node("a04", a04_node)
    graph.add_node("a05", a05_node)
    graph.add_node("a06", a06_node)
    graph.add_node("a07", a07_node)
    graph.add_node("policy", policy_node)
    graph.add_node("human_review", human_review_node)

    graph.add_node("approved", approved_node)
    graph.add_node("rejected", rejected_node)
    graph.add_node("request_evidence", request_evidence_node)
    graph.add_node("escalation", escalation_node)
    graph.add_node("closure", closure_node)

    graph.add_edge(START, "a01")

    graph.add_conditional_edges(
        "a01",
        route_after_a01,
        {
            "review": "human_review",
            "normalizer": "normalizer",
        },
    )

    graph.add_edge("normalizer", "a02")

    graph.add_conditional_edges(
        "a02",
        route_after_a02,
        {
            "review": "human_review",
            "trace": "a03",
        },
    )

    graph.add_conditional_edges(
        "a03",
        route_after_a03,
        {
            "review": "human_review",
            "parallel": "parallel_start",
        },
    )

    # A04 and A05 run in parallel.
    graph.add_edge("parallel_start", "a04")
    graph.add_edge("parallel_start", "a05")

    # A06 starts only after both branches finish.
    graph.add_edge(["a04", "a05"], "a06")

    graph.add_edge("a06", "a07")
    graph.add_edge("a07", "policy")
    graph.add_edge("policy", "human_review")

    graph.add_conditional_edges(
        "human_review",
        route_after_human_review,
        {
            "approved": "approved",
            "rejected": "rejected",
            "request_evidence": "request_evidence",
            "escalate": "escalation",
        },
    )

    graph.add_edge("approved", "closure")
    graph.add_edge("rejected", "closure")
    graph.add_edge("request_evidence", "closure")
    graph.add_edge("escalation", "closure")

    graph.add_edge("closure", END)

    return graph.compile(checkpointer=checkpointer)






import pytest


@pytest.mark.parametrize(
    ("decision", "expected_status"),
    [
        ("APPROVE", "INVESTIGATION_APPROVED"),
        ("REJECT", "INVESTIGATION_REJECTED"),
        ("REQUEST_EVIDENCE", "EVIDENCE_PENDING"),
        ("ESCALATE", "ESCALATED"),
    ],
)
def test_langgraph_human_review_resume(
    monkeypatch,
    decision,
    expected_status,
):
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command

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

    workflow_id = f"WF-REVIEW-{decision}"

    config = {
        "configurable": {
            "thread_id": workflow_id,
        }
    }

    initial_state = {
        "workflow_id": workflow_id,
        "case_id": f"CASE-{decision}",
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

    # Start workflow; it should pause at human review.
    paused_result = graph.invoke(
        initial_state,
        config=config,
    )

    assert paused_result["status"] == "REVIEW_REQUIRED"

    # Resume workflow with human decision.
    final_result = graph.invoke(
        Command(
            resume={
                "decision": decision,
                "reviewer_id": "TEST-REVIEWER-001",
                "reviewer_role": "QUALITY_MANAGER",
                "rationale": "Automated workflow integration test",
            }
        ),
        config=config,
    )

    assert final_result["status"] == expected_status
    assert final_result["review_status"] == decision
    assert final_result["workflow_stage"] == "WORKFLOW_CLOSED"
