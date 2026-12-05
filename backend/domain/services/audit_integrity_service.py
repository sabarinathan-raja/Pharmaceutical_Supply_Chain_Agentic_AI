
from datetime import timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.models import AuditEvent
from backend.domain.services.audit_service import (
    generate_event_hash,
)


AUTH_ACTIONS = {
    "AUTH_LOGIN_SUCCESS",
    "AUTH_LOGIN_FAILED",
    "AUTH_ACCOUNT_LOCKED",
    "AUTH_LOGOUT_SUCCESS",
    "AUTH_TOKEN_REFRESH_SUCCESS",
    "AUTH_TOKEN_REFRESH_FAILED",
    "AUTH_SESSION_REVOKED",
    "AUTH_ALL_SESSIONS_REVOKED",
}


def normalize_timestamp(timestamp):
    """Normalize database timestamps to UTC-aware datetime."""
    if timestamp is None:
        return None

    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=timezone.utc)

    return timestamp.astimezone(timezone.utc)


def verify_authentication_audit_integrity(
    db: Session,
) -> dict:

    events = db.execute(
        select(AuditEvent).order_by(
            AuditEvent.timestamp.asc(),
            AuditEvent.audit_id.asc(),
        )
    ).scalars().all()

    previous_event_hash = None
    checked_auth_events = 0
    invalid_events = []

    for event in events:

        # Verify chain linkage for every event.
        if event.prev_hash != previous_event_hash:
            if event.action in AUTH_ACTIONS:
                invalid_events.append({
                    "audit_id": event.audit_id,
                    "reason": "PREVIOUS_HASH_MISMATCH",
                })

        if event.action in AUTH_ACTIONS:
            checked_auth_events += 1

            normalized_timestamp = normalize_timestamp(
                event.timestamp
            )

            hash_payload = {
                "audit_id": event.audit_id,
                "actor": event.actor,
                "action": event.action,
                "timestamp": normalized_timestamp.isoformat(),
                "details": event.details or {},
            }

            expected_hash = generate_event_hash(
                hash_payload,
                event.prev_hash,
            )

            if expected_hash != event.event_hash:
                invalid_events.append({
                    "audit_id": event.audit_id,
                    "reason": "EVENT_HASH_MISMATCH",
                })

        previous_event_hash = event.event_hash

    return {
        "status": (
            "VALID"
            if not invalid_events
            else "INVALID"
        ),
        "checked_auth_events": checked_auth_events,
        "invalid_event_count": len(invalid_events),
        "invalid_events": invalid_events,
    }
