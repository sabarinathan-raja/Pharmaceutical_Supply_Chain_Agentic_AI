from datetime import datetime, timezone
from uuid import uuid4


class InvestigationAgent:

    def __init__(self):
        self.agent_version = "a07-mvp-v1"

    # --------------------------------
    # 1. Generate case ID
    # --------------------------------

    def generate_case_id(self):

        return f"CASE-{uuid4().hex[:10].upper()}"

    # --------------------------------
    # 2. Build chronology
    # --------------------------------

    def build_chronology(self, trace_result):

        timeline = trace_result.get("timeline", [])

        chronology = []

        for event in timeline:

            chronology.append({
                "event_id": event.get("event_id"),
                "event_time": event.get("event_time"),
                "business_step": event.get("business_step"),
                "location": event.get("location"),
                "partner_id": event.get("partner_id")
            })

        chronology.sort(
            key=lambda item: item.get("event_time") or ""
        )

        return chronology

    # --------------------------------
    # 3. Collect all findings
    # --------------------------------

    def collect_findings(
        self,
        identity_result,
        trace_result,
        risk_result,
        cold_chain_result,
        regulatory_result
    ):

        findings = []

        # Identity findings
        for item in identity_result.get("findings", []):

            findings.append({
                "source_agent": "A02",
                "category": "IDENTITY",
                "description": item,
                "severity": "REVIEW",
                "evidence_refs": []
            })

        # Traceability findings
        for item in trace_result.get("findings", []):

            if isinstance(item, dict):
                description = item.get("description", str(item))
                reason_code = item.get("reason_code")
            else:
                description = str(item)
                reason_code = None

            findings.append({
                "source_agent": "A03",
                "category": "TRACEABILITY",
                "reason_code": reason_code,
                "description": description,
                "severity": "REVIEW",
                "evidence_refs": trace_result.get(
                    "evidence_refs", []
                )
            })

        # Counterfeit risk findings
        for item in risk_result.get("findings", []):

            findings.append({
                "source_agent": "A04",
                "category": "COUNTERFEIT_RISK",
                "reason_code": item.get("reason_code"),
                "description": item.get("description"),
                "severity": "RISK_SIGNAL",
                "evidence_refs": item.get(
                    "evidence_refs", []
                )
            })

        # Cold chain findings
        for item in cold_chain_result.get("findings", []):

            findings.append({
                "source_agent": "A05",
                "category": "COLD_CHAIN",
                "reason_code": item.get("reason_code"),
                "description": item.get("description"),
                "severity": "REVIEW",
                "evidence_refs": [
                    item.get("observation_id")
                ] if item.get("observation_id") else []
            })

        # Regulatory evidence findings
        for item in regulatory_result.get("findings", []):

            findings.append({
                "source_agent": "A06",
                "category": "REGULATORY_EVIDENCE",
                "description": item.get(
                    "supporting_text", ""
                ),
                "severity": "EVIDENCE",
                "evidence_refs": [
                    item.get("source_id")
                ] if item.get("source_id") else [],
                "document_id": item.get("source_id"),
                "version": item.get("version"),
                "page_number": item.get("page_number")
            })

        return findings

    # --------------------------------
    # 4. Collect missing data
    # --------------------------------

    def collect_missing_data(
        self,
        trace_result,
        risk_result,
        cold_chain_result,
        regulatory_result
    ):

        missing = []

        missing.extend(
            trace_result.get("missing_steps", [])
        )

        missing.extend(
            risk_result.get("missing_data", [])
        )

        missing.extend(
            cold_chain_result.get("data_quality_flags", [])
        )

        missing.extend(
            regulatory_result.get("applicability_caveats", [])
        )

        missing.extend(
            regulatory_result.get("missing_data", [])
        )

        return list(dict.fromkeys(missing))

    # --------------------------------
    # 5. Collect evidence references
    # --------------------------------

    def collect_evidence_refs(self, *results):

        references = []

        for result in results:

            references.extend(
                result.get("evidence_refs", [])
            )

        # Keep only non-empty unique references
        unique = []

        for reference in references:

            if reference and reference not in unique:
                unique.append(reference)

        return unique

    # --------------------------------
    # 6. Create risk summary
    # --------------------------------

    def create_risk_summary(self, risk_result):

        return {
            "risk_score": risk_result.get("risk_score"),
            "risk_level": risk_result.get("risk_level"),
            "risk_status": risk_result.get("status"),
            "decision": "HUMAN_REVIEW_REQUIRED"
        }

    # --------------------------------
    # 7. Create follow-up actions
    # --------------------------------

    def create_followups(
        self,
        findings,
        missing_data
    ):

        followups = []

        categories = {
            item.get("category")
            for item in findings
        }

        if "IDENTITY" in categories:

            followups.append(
                "Verify product, serial and batch against trusted master data"
            )

        if "TRACEABILITY" in categories:

            followups.append(
                "Request missing EPCIS events from the relevant trading partner"
            )

        if "COUNTERFEIT_RISK" in categories:

            followups.append(
                "Investigate risk indicators and verify supporting source records"
            )

        if "COLD_CHAIN" in categories:

            followups.append(
                "Review sensor records, calibration and approved excursion procedure"
            )

        if "REGULATORY_EVIDENCE" in categories:

            followups.append(
                "Ask QA/Regulatory to confirm source applicability"
            )

        if missing_data:

            followups.append(
                "Collect missing information before final case disposition"
            )

        return followups

    # --------------------------------
    # 8. Generate complete report
    # --------------------------------

    def generate_investigation_report(
        self,
        workflow_id,
        product_data,
        identity_result,
        trace_result,
        risk_result,
        cold_chain_result,
        regulatory_result
    ):

        case_id = self.generate_case_id()

        chronology = self.build_chronology(
            trace_result
        )

        findings = self.collect_findings(
            identity_result,
            trace_result,
            risk_result,
            cold_chain_result,
            regulatory_result
        )

        missing_data = self.collect_missing_data(
            trace_result,
            risk_result,
            cold_chain_result,
            regulatory_result
        )

        evidence_refs = self.collect_evidence_refs(
            trace_result,
            risk_result,
            cold_chain_result,
            regulatory_result
        )

        risk_summary = self.create_risk_summary(
            risk_result
        )

        followups = self.create_followups(
            findings,
            missing_data
        )

        return {

            "case_id": case_id,

            "workflow_id": workflow_id,

            "status": "PENDING_HUMAN_REVIEW",

            "created_at": datetime.now(
                timezone.utc
            ).isoformat(),

            "agent_version": self.agent_version,

            "product": product_data,

            "chronology": chronology,

            "findings": findings,

            "risk_summary": risk_summary,

            "evidence_refs": evidence_refs,

            "missing_data": missing_data,

            "follow_up_actions": followups,

            "confidence": None,

            "confidence_note": (
                "Not calculated. Human review and "
                "validated evidence assessment required."
            ),

            "human_review_required": True,

            "final_decision": None
        }