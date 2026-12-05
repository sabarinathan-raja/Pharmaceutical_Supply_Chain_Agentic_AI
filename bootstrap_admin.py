from getpass import getpass
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select, func

from backend.database.connection import SessionLocal
from backend.database.models import User, AuditEvent
from backend.core.security import hash_password
from backend.domain.services.auth_service import validate_password_policy
from backend.domain.services.audit_service import (
    acquire_audit_chain_lock,
    get_latest_audit_event,
    generate_event_hash,
)

EMAIL = "sabarinathan9201@gmail.com"
FULL_NAME = "Sabarinathan"

db = SessionLocal()

try:
    with db.begin():
        # Serialize first-admin provisioning.
        acquire_audit_chain_lock(db)

        existing_admins = db.execute(
            select(func.count())
            .select_from(User)
            .where(User.role == "ADMIN")
        ).scalar_one()

        if existing_admins:
            raise RuntimeError(
                "An ADMIN already exists. Bootstrap stopped."
            )

        existing_user = db.execute(
            select(User).where(User.email == EMAIL)
        ).scalar_one_or_none()

        if existing_user:
            raise RuntimeError(
                "This email already exists. No changes made."
            )

        password = getpass("Create ADMIN password: ")
        confirm = getpass("Confirm ADMIN password: ")

        if password != confirm:
            raise ValueError("Passwords do not match.")

        validate_password_policy(password)

        user_id = f"USR-{uuid4().hex[:16].upper()}"

        admin = User(
            user_id=user_id,
            email=EMAIL,
            full_name=FULL_NAME,
            password_hash=hash_password(password),
            role="ADMIN",
            is_active=True,
            failed_login_attempts=0,
        )

        db.add(admin)
        db.flush()

        previous = get_latest_audit_event(db)
        previous_hash = previous.event_hash if previous else None

        audit_id = str(uuid4())
        timestamp = datetime.now(timezone.utc)

        details = {
            "email": EMAIL,
            "role": "ADMIN",
            "method": "CONTROLLED_FIRST_ADMIN_BOOTSTRAP",
        }

        payload = {
            "audit_id": audit_id,
            "actor": "SYSTEM_BOOTSTRAP",
            "action": "ADMIN_ACCOUNT_BOOTSTRAPPED",
            "timestamp": timestamp.isoformat(),
            "details": details,
        }

        db.add(AuditEvent(
            audit_id=audit_id,
            actor="SYSTEM_BOOTSTRAP",
            action="ADMIN_ACCOUNT_BOOTSTRAPPED",
            timestamp=timestamp,
            prev_hash=previous_hash,
            event_hash=generate_event_hash(
                payload,
                previous_hash,
            ),
            case_id=None,
            details=details,
        ))

    print("\nADMIN ACCOUNT CREATED SUCCESSFULLY")
    print("EMAIL:", EMAIL)
    print("ROLE: ADMIN")
    print("USER ID:", user_id)
    print("AUDIT: RECORDED")

except Exception as exc:
    db.rollback()
    print("\nADMIN CREATION STOPPED:", str(exc))

finally:
    db.close()
