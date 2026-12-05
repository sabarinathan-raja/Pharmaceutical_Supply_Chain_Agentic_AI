
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.models import User
from backend.core.security import (
    hash_password,
    verify_password,
)
from backend.domain.services.audit_service import (
    record_authentication_event,
)


MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


def validate_password_policy(password: str) -> None:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")

    if not any(char.isupper() for char in password):
        raise ValueError("Password must contain an uppercase letter")

    if not any(char.islower() for char in password):
        raise ValueError("Password must contain a lowercase letter")

    if not any(char.isdigit() for char in password):
        raise ValueError("Password must contain a number")

    if not any(not char.isalnum() for char in password):
        raise ValueError("Password must contain a special character")


def register_user(
    db: Session,
    email: str,
    full_name: str,
    password: str,
) -> User:

    validate_password_policy(password)

    normalized_email = email.strip().lower()

    existing = db.execute(
        select(User).where(User.email == normalized_email)
    ).scalar_one_or_none()

    if existing:
        raise ValueError("Email already registered")

    user = User(
        user_id=f"USR-{uuid4().hex[:16].upper()}",
        email=normalized_email,
        full_name=full_name.strip(),
        password_hash=hash_password(password),
        role="OPERATOR",
        is_active=True,
        failed_login_attempts=0,
    )

    try:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    except Exception:
        db.rollback()
        raise


def authenticate_user(
    db: Session,
    email: str,
    password: str,
):
    normalized_email = email.strip().lower()

    try:
        user = db.execute(
            select(User)
            .where(User.email == normalized_email)
            .with_for_update()
        ).scalar_one_or_none()

        if not user:
            record_authentication_event(
                db,
                actor="UNKNOWN",
                action="AUTH_LOGIN_FAILED",
                details={"reason": "INVALID_CREDENTIALS"},
            )
            db.commit()
            return None

        now = datetime.now(timezone.utc)

        if not user.is_active:
            record_authentication_event(
                db,
                actor=user.user_id,
                action="AUTH_LOGIN_FAILED",
                details={"reason": "INACTIVE_ACCOUNT"},
            )
            db.commit()
            return None

        locked_until = user.locked_until

        # SQLite may return a naive datetime for timezone columns.
        if locked_until and locked_until.tzinfo is None:
            locked_until = locked_until.replace(
                tzinfo=timezone.utc
            )

        if locked_until and locked_until > now:
            record_authentication_event(
                db,
                actor=user.user_id,
                action="AUTH_LOGIN_FAILED",
                details={"reason": "ACCOUNT_LOCKED"},
            )
            db.commit()
            return None

        # Clear an expired lock before processing the attempt.
        if locked_until and locked_until <= now:
            user.locked_until = None
            user.failed_login_attempts = 0

        if not verify_password(password, user.password_hash):
            user.failed_login_attempts += 1

            if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
                user.locked_until = (
                    now + timedelta(minutes=LOCKOUT_MINUTES)
                )

                record_authentication_event(
                    db,
                    actor=user.user_id,
                    action="AUTH_ACCOUNT_LOCKED",
                    details={
                        "failed_attempts": user.failed_login_attempts,
                        "lockout_minutes": LOCKOUT_MINUTES,
                    },
                )
            else:
                record_authentication_event(
                    db,
                    actor=user.user_id,
                    action="AUTH_LOGIN_FAILED",
                    details={"reason": "INVALID_CREDENTIALS"},
                )

            db.commit()
            return None

        # Successful authentication
        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now

        record_authentication_event(
            db,
            actor=user.user_id,
            action="AUTH_LOGIN_SUCCESS",
            details={"result": "SUCCESS"},
        )

        db.commit()
        db.refresh(user)

        return user

    except Exception:
        db.rollback()
        raise
