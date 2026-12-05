
import hashlib
import json
import uuid

from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from backend.database.models import (
    AuditEvent,
    HumanDecision,
)


# ==========================================
# HASH UTILITIES
# ==========================================

def generate_event_hash(
    payload: dict,
    previous_hash: str | None = None,
) -> str:

    hash_payload = {
        "previous_hash": previous_hash,
        "payload": payload,
    }

    serialized = json.dumps(
        hash_payload,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()


# ==========================================
# AUDIT CHAIN
# ==========================================

def get_latest_audit_event(
    db: Session,
) -> AuditEvent | None:

    statement = (
        select(AuditEvent)
        .order_by(
            AuditEvent.timestamp.desc(),
            AuditEvent.audit_id.desc(),
        )
        .limit(1)
    )

    return db.execute(statement).scalar_one_or_none()


def acquire_audit_chain_lock(db: Session) -> None:
    """
    Serialize audit-chain writes on PostgreSQL.
    """

    dialect = db.get_bind().dialect.name

    if dialect == "postgresql":

        db.execute(
            text(
                "SELECT pg_advisory_xact_lock(:lock_id)"
            ),
            {"lock_id": 784512369},
        )


# ==========================================
# RECORD HUMAN REVIEW
# ==========================================

def record_human_review_decision(
    db: Session,
    decision_record: dict,
) -> dict:

    required_fields = [
        "case_id",
        "reviewer_id",
        "reviewer_role",
        "decision",
        "reason",
    ]

    for field in required_fields:

        if not decision_record.get(field):
            raise ValueError(
                f"Missing required decision field: {field}"
            )

    allowed_decisions = {
        "APPROVE",
        "REJECT",
        "REQUEST_EVIDENCE",
        "ESCALATE",
    }

    decision = str(
        decision_record["decision"]
    ).strip().upper()

    if decision not in allowed_decisions:
        raise ValueError("Invalid human decision")

    case_id = str(decision_record["case_id"])

    reviewer_id = str(
        decision_record["reviewer_id"]
    )

    reviewer_role = str(
        decision_record["reviewer_role"]
    )

    reason = str(decision_record["reason"])

    decision_id = str(uuid.uuid4())
    audit_id = str(uuid.uuid4())

    decided_at = datetime.now(timezone.utc)

    authorization_context = {
        "workflow_id": decision_record.get("workflow_id"),
        "reviewer_role": reviewer_role,
        "comments": decision_record.get("comments", ""),
        "requested_evidence": decision_record.get(
            "requested_evidence", []
        ),
        "decision_source": "HUMAN_REVIEW",
    }

    # --------------------------------------
    # Lock audit chain and get previous hash
    # --------------------------------------

    acquire_audit_chain_lock(db)

    previous_event = get_latest_audit_event(db)

    previous_hash = (
        previous_event.event_hash
        if previous_event
        else None
    )

    # --------------------------------------
    # Save human decision
    # --------------------------------------

    human_decision = HumanDecision(
        decision_id=decision_id,
        case_id=case_id,
        actor=reviewer_id,
        role=reviewer_role,
        decision=decision,
        rationale=reason,
        decided_at=decided_at,
        authorization_context=authorization_context,
    )

    db.add(human_decision)

    # --------------------------------------
    # Prepare audit event
    # --------------------------------------

    audit_details = {
        "decision_id": decision_id,
        "workflow_id": decision_record.get("workflow_id"),
        "reviewer_role": reviewer_role,
        "decision": decision,
        "reason": reason,
        "comments": decision_record.get("comments", ""),
        "requested_evidence": decision_record.get(
            "requested_evidence", []
        ),
    }

    hash_payload = {
        "audit_id": audit_id,
        "case_id": case_id,
        "actor": reviewer_id,
        "action": "HUMAN_REVIEW_DECISION_RECORDED",
        "timestamp": decided_at.isoformat(),
        "details": audit_details,
    }

    event_hash = generate_event_hash(
        hash_payload,
        previous_hash,
    )

    audit_event = AuditEvent(
        audit_id=audit_id,
        actor=reviewer_id,
        action="HUMAN_REVIEW_DECISION_RECORDED",
        timestamp=decided_at,
        prev_hash=previous_hash,
        event_hash=event_hash,
        case_id=case_id,
        details=audit_details,
    )

    db.add(audit_event)

    # Flush writes inside the current transaction.
    # The caller controls commit or rollback.
    db.flush()

    return {
        "decision_id": decision_id,
        "audit_id": audit_id,
        "case_id": case_id,
        "decision": decision,
        "reviewer_id": reviewer_id,
        "timestamp": decided_at.isoformat(),
        "previous_hash": previous_hash,
        "event_hash": event_hash,
        "audit_status": "RECORDED",
    }

def record_authentication_event(
    db: Session,
    actor: str,
    action: str,
    details: dict | None = None,
) -> AuditEvent:

    allowed_actions = {
        "AUTH_LOGIN_SUCCESS",
        "AUTH_LOGIN_FAILED",
        "AUTH_ACCOUNT_LOCKED",
        "AUTH_LOGOUT_SUCCESS",
        "AUTH_TOKEN_REFRESH_SUCCESS",
        "AUTH_TOKEN_REFRESH_FAILED",
        "AUTH_SESSION_REVOKED",
        "AUTH_ALL_SESSIONS_REVOKED",
    }

    if action not in allowed_actions:
        raise ValueError(
            f"Invalid authentication audit action: {action}"
        )

    acquire_audit_chain_lock(db)

    previous_event = get_latest_audit_event(db)

    previous_hash = (
        previous_event.event_hash
        if previous_event
        else None
    )

    audit_id = str(uuid.uuid4())
    timestamp = datetime.now(timezone.utc)

    safe_details = details or {}

    hash_payload = {
        "audit_id": audit_id,
        "actor": actor,
        "action": action,
        "timestamp": timestamp.isoformat(),
        "details": safe_details,
    }

    event_hash = generate_event_hash(
        hash_payload,
        previous_hash,
    )

    event = AuditEvent(
        audit_id=audit_id,
        actor=actor,
        action=action,
        timestamp=timestamp,
        prev_hash=previous_hash,
        event_hash=event_hash,
        case_id=None,
        details=safe_details,
    )

    db.add(event)
    db.flush()

    return event
