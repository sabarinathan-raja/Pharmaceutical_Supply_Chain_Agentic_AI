
from typing import TypedDict, Annotated, Any
import operator


class PharmaWorkflowState(TypedDict, total=False):

    # ======================================
    # 1. WORKFLOW IDENTIFICATION
    # ======================================

    workflow_id: str
    case_id: str
    tenant_id: str
    actor_id: str
    jurisdiction: str
    as_of_date: str

    # ======================================
    # 2. REQUEST INFORMATION
    # ======================================

    request: dict[str, Any]
    epcis_event: dict[str, Any]

    # ======================================
    # 3. RAW AND NORMALIZED EVENTS
    # ======================================

    raw_events: list[dict[str, Any]]
    raw_event_refs: list[str]

    normalized_events: list[dict[str, Any]]
    normalized_event_refs: list[str]

    normalization_result: dict[str, Any]

    # ======================================
    # 4. PRODUCT INFORMATION
    # ======================================

    product_data: dict[str, Any]
    product_gtin: str
    serial_number: str
    product_refs: list[str]

    # ======================================
    # 5. TRACEABILITY INFORMATION
    # ======================================

    trace_graph_ref: str
    trace_result: dict[str, Any]

    aggregation_checks: list[dict[str, Any]]
    route_checks: list[dict[str, Any]]

    # ======================================
    # 6. SHIPMENT AND COLD CHAIN
    # ======================================

    shipment_id: str
    shipment_data: dict[str, Any]

    sensor_readings: list[dict[str, Any]]

    product_profiles: dict[str, dict[str, Any]]
    product_profile: dict[str, Any]

    telemetry_findings: list[dict[str, Any]]
    cold_chain_result: dict[str, Any]

    # ======================================
    # 7. INDIVIDUAL AGENT RESULTS
    # ======================================

    intake_result: dict[str, Any]
    identity_result: dict[str, Any]
    risk_result: dict[str, Any]
    regulatory_result: dict[str, Any]
    investigation_report: dict[str, Any]

    # ======================================
    # 8. FINDINGS AND EVIDENCE
    # ======================================

    anomaly_findings: list[dict[str, Any]]

    evidence_refs: list[str]
    missing_data: list[str]
    missing_evidence: list[str]

    evidence_aggregation: dict[str, Any]

    failed_agents: list[str]
    missing_agents: list[str]

    # ======================================
    # 9. RISK AND POLICY
    # ======================================

    risk_summary: dict[str, Any]

    policy_version: str
    policy_result: dict[str, Any]
    policy_violations: list[str]

    # ======================================
    # 10. HUMAN REVIEW AND APPROVAL
    # ======================================

    review_status: str

    approvals: list[dict[str, Any]]

    human_decision: dict[str, Any]

    reviewer_id: str
    reviewer_role: str

    requested_evidence: list[str]

    # ======================================
    # 11. AUDIT INFORMATION
    # ======================================

    audit_refs: Annotated[list[str], operator.add]

    audit_result: dict[str, Any]
    audit_status: str

    # ======================================
    # 12. WORKFLOW CONTROL
    # ======================================

    status: str
    current_agent: str
    workflow_stage: str

    # ======================================
    # 13. MODEL AND PROMPT TRACKING
    # ======================================

    prompt_version: str
    model_versions: dict[str, str]
    index_version: str

    # ======================================
    # 14. COST AND TOKEN TRACKING
    # ======================================

    token_usage: int
    cost: float

    # ======================================
    # 15. ERROR TRACKING
    # ======================================

    errors: Annotated[list[str], operator.add]

    # ======================================
    # 16. ADDITIONAL AGENT CONTEXT
    # ======================================

    agent_context: dict[str, Any]

    final_result: dict[str, Any]
