
from sqlalchemy.orm import Session

from backend.repositories.pharma_repository import (
    EPCISEventRepository,
    InvestigationRepository,
    EvidenceRepository,
    HumanDecisionRepository,
    AuditRepository
)


# ==========================================
# CREATE INVESTIGATION
# ==========================================

def create_investigation_service(
    db: Session,
    data: dict
):

    try:

        case = InvestigationRepository.create(
            db,
            data
        )

        AuditRepository.create(
            db=db,
            actor=data.get("owner", "SYSTEM"),
            action="INVESTIGATION_CREATED",
            case_id=case.case_id,
            details={
                "workflow_id": case.workflow_id
            }
        )

        db.commit()
        db.refresh(case)

        return case

    except Exception:
        db.rollback()
        raise


# ==========================================
# SAVE EPCIS EVENT
# ==========================================

def save_epcis_event_service(
    db: Session,
    data: dict
):

    try:

        event, created = EPCISEventRepository.create(
            db,
            data
        )

        if created:

            AuditRepository.create(
                db=db,
                actor=data.get("partner_id", "SYSTEM"),
                action="EPCIS_EVENT_RECEIVED",
                details={
                    "event_id": event.event_id,
                    "payload_hash": event.payload_hash
                }
            )

        db.commit()
        db.refresh(event)

        return {
            "event": event,
            "created": created
        }

    except Exception:
        db.rollback()
        raise


# ==========================================
# UPDATE INVESTIGATION
# ==========================================

def update_investigation_service(
    db: Session,
    case_id: str,
    status: str,
    risk_summary: dict | None = None
):

    try:

        case = InvestigationRepository.update_status(
            db,
            case_id,
            status,
            risk_summary
        )

        if not case:
            raise ValueError("Investigation case not found")

        AuditRepository.create(
            db=db,
            actor="SYSTEM",
            action="INVESTIGATION_STATUS_UPDATED",
            case_id=case_id,
            details={
                "status": status
            }
        )

        db.commit()
        db.refresh(case)

        return case

    except Exception:
        db.rollback()
        raise


# ==========================================
# SAVE EVIDENCE REFERENCES
# ==========================================

def save_evidence_service(
    db: Session,
    case_id: str,
    evidence_items: list[dict]
):

    try:

        saved_items = []

        for item in evidence_items:

            evidence_data = {
                **item,
                "case_id": case_id
            }

            evidence = EvidenceRepository.create(
                db,
                evidence_data
            )

            saved_items.append(evidence)

        AuditRepository.create(
            db=db,
            actor="SYSTEM",
            action="EVIDENCE_REFERENCES_SAVED",
            case_id=case_id,
            details={
                "count": len(saved_items)
            }
        )

        db.commit()

        return saved_items

    except Exception:
        db.rollback()
        raise


# ==========================================
# GET EVIDENCE
# ==========================================

def get_evidence_service(
    db: Session,
    case_id: str
):

    return EvidenceRepository.get_by_case(
        db,
        case_id
    )


# ==========================================
# SAVE HUMAN DECISION
# ==========================================

def save_human_decision_service(
    db: Session,
    data: dict
):

    try:

        decision = HumanDecisionRepository.create(
            db,
            data
        )

        AuditRepository.create(
            db=db,
            actor=data["actor"],
            action="HUMAN_DECISION_RECORDED",
            case_id=data["case_id"],
            details={
                "decision": data["decision"],
                "role": data["role"],
                "rationale": data["rationale"]
            }
        )

        db.commit()
        db.refresh(decision)

        return decision

    except Exception:
        db.rollback()
        raise
