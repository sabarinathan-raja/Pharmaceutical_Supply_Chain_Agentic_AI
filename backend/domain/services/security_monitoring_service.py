
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from backend.database.models import AuditEvent, User


FAILED_LOGIN_ACTION = "AUTH_LOGIN_FAILED"
LOCKED_ACTION = "AUTH_ACCOUNT_LOCKED"


def get_authentication_security_report(
    db: Session,
    window_minutes: int = 15,
    failure_threshold: int = 3,
) -> dict:

    now = datetime.now(timezone.utc)
    since = now - timedelta(minutes=window_minutes)

    failed_events = db.execute(
        select(
            AuditEvent.actor,
            func.count(AuditEvent.audit_id).label("failure_count"),
        )
        .where(
            AuditEvent.action == FAILED_LOGIN_ACTION,
            AuditEvent.timestamp >= since,
        )
        .group_by(AuditEvent.actor)
    ).all()

    suspicious_accounts = []

    for row in failed_events:
        if row.failure_count >= failure_threshold:
            suspicious_accounts.append({
                "actor": row.actor,
                "failed_attempts": row.failure_count,
                "risk_level": (
                    "HIGH"
                    if row.failure_count >= 5
                    else "MEDIUM"
                ),
            })

    locked_events = db.execute(
        select(func.count(AuditEvent.audit_id))
        .where(
            AuditEvent.action == LOCKED_ACTION,
            AuditEvent.timestamp >= since,
        )
    ).scalar_one()

    return {
        "window_minutes": window_minutes,
        "failure_threshold": failure_threshold,
        "total_failed_logins": sum(
            row.failure_count for row in failed_events
        ),
        "suspicious_accounts": suspicious_accounts,
        "accounts_with_suspicious_activity": len(
            suspicious_accounts
        ),
        "account_lockout_events": locked_events,
        "generated_at": now.isoformat(),
    }
