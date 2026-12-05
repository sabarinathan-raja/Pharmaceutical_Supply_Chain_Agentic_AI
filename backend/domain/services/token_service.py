
import hashlib
import secrets

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from backend.database.models import (
    RefreshToken,
    RevokedToken,
    User,
    UserSession,
)


REFRESH_TOKEN_EXPIRE_DAYS = 7


class RefreshTokenError(Exception):
    """Base exception for refresh token operations."""
    pass


class InvalidRefreshTokenError(RefreshTokenError):
    """Raised when a refresh token is invalid or expired."""
    pass


class RefreshTokenReuseError(RefreshTokenError):
    """Raised when a previously revoked refresh token is reused."""
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_datetime(value):
    """Normalize database datetime values to UTC-aware datetime."""
    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


# --------------------------------------------------
# CREATE USER SESSION
# --------------------------------------------------

def create_user_session(
    db: Session,
    user_id: str,
    device_name: str = "Unknown device",
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> UserSession:

    now = utc_now()

    session = UserSession(
        session_id=str(uuid4()),
        user_id=user_id,
        device_name=device_name,
        user_agent=user_agent,
        ip_address=ip_address,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(
            days=REFRESH_TOKEN_EXPIRE_DAYS
        ),
        revoked_at=None,
    )

    db.add(session)
    db.flush()

    return session


# --------------------------------------------------
# CREATE REFRESH TOKEN
# --------------------------------------------------

def create_refresh_token(
    db: Session,
    user_id: str,
    session_id: str,
    family_id: str | None = None,
) -> str:

    raw_token = secrets.token_urlsafe(48)
    now = utc_now()

    record = RefreshToken(
        token_id=str(uuid4()),
        user_id=user_id,
        session_id=session_id,
        token_hash=hash_refresh_token(raw_token),
        family_id=family_id or str(uuid4()),
        created_at=now,
        expires_at=now + timedelta(
            days=REFRESH_TOKEN_EXPIRE_DAYS
        ),
        revoked_at=None,
        replaced_by=None,
    )

    db.add(record)
    db.flush()

    return raw_token


# --------------------------------------------------
# ROTATE REFRESH TOKEN
# --------------------------------------------------

def rotate_refresh_token(
    db: Session,
    raw_token: str,
) -> dict:

    try:
        token_hash = hash_refresh_token(raw_token)

        record = db.execute(
            select(RefreshToken)
            .where(
                RefreshToken.token_hash == token_hash
            )
            .with_for_update()
        ).scalar_one_or_none()

        if record is None:
            raise InvalidRefreshTokenError(
                "Invalid refresh token"
            )

        now = utc_now()

        # ------------------------------------------
        # DETECT REFRESH TOKEN REUSE
        # ------------------------------------------

        if record.revoked_at is not None:

            # Revoke all active tokens in this family.
            db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.family_id == record.family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(
                    revoked_at=now
                )
            )

            # Revoke the compromised device session.
            db.execute(
                update(UserSession)
                .where(
                    UserSession.session_id == record.session_id,
                    UserSession.revoked_at.is_(None),
                )
                .values(
                    revoked_at=now
                )
            )

            # Commit security revocation before raising.
            # Otherwise the caller's rollback could undo it.
            db.commit()

            raise RefreshTokenReuseError(
                "Refresh token reuse detected"
            )

        # ------------------------------------------
        # CHECK TOKEN EXPIRY
        # ------------------------------------------

        token_expiry = normalize_datetime(
            record.expires_at
        )

        if token_expiry is None or token_expiry <= now:
            raise InvalidRefreshTokenError(
                "Refresh token expired"
            )

        # ------------------------------------------
        # CHECK USER AND SESSION
        # ------------------------------------------

        session = db.execute(
            select(UserSession)
            .where(
                UserSession.session_id == record.session_id
            )
            .with_for_update()
        ).scalar_one_or_none()

        user = db.get(
            User,
            record.user_id,
        )

        if session is None:
            raise InvalidRefreshTokenError(
                "Session not found"
            )

        session_expiry = normalize_datetime(
            session.expires_at
        )

        if (
            session.revoked_at is not None
            or session_expiry is None
            or session_expiry <= now
        ):
            raise InvalidRefreshTokenError(
                "Session is inactive or expired"
            )

        if user is None or not user.is_active:
            raise InvalidRefreshTokenError(
                "User is inactive"
            )

        # ------------------------------------------
        # CREATE REPLACEMENT TOKEN
        # ------------------------------------------

        new_token_id = str(uuid4())

        new_raw_token = secrets.token_urlsafe(48)

        replacement = RefreshToken(
            token_id=new_token_id,
            user_id=record.user_id,
            session_id=record.session_id,
            token_hash=hash_refresh_token(
                new_raw_token
            ),
            family_id=record.family_id,
            created_at=now,
            expires_at=now + timedelta(
                days=REFRESH_TOKEN_EXPIRE_DAYS
            ),
            revoked_at=None,
            replaced_by=None,
        )

        db.add(replacement)

        # Revoke the previous token.
        record.revoked_at = now
        record.replaced_by = new_token_id

        # Update device activity.
        session.last_seen_at = now

        db.flush()

        # IMPORTANT:
        # No commit here.
        # The API route commits token rotation and
        # authentication audit event together.

        return {
            "user_id": user.user_id,
            "session_id": session.session_id,
            "refresh_token": new_raw_token,
        }

    except RefreshTokenError:
        raise

    except Exception:
        db.rollback()
        raise


# --------------------------------------------------
# REVOKE ONE USER SESSION
# --------------------------------------------------

def revoke_user_session(
    db: Session,
    user_id: str,
    session_id: str,
) -> bool:

    try:
        session = db.execute(
            select(UserSession)
            .where(
                UserSession.session_id == session_id,
                UserSession.user_id == user_id,
            )
            .with_for_update()
        ).scalar_one_or_none()

        if session is None:
            return False

        now = utc_now()

        session.revoked_at = (
            session.revoked_at or now
        )

        # Revoke all active refresh tokens for this session.
        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.session_id == session_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(
                revoked_at=now
            )
        )

        db.flush()

        # Caller commits revocation and audit together.
        return True

    except Exception:
        db.rollback()
        raise


# --------------------------------------------------
# REVOKE ALL USER SESSIONS
# --------------------------------------------------

def revoke_all_user_sessions(
    db: Session,
    user_id: str,
) -> int:

    try:
        now = utc_now()

        result = db.execute(
            update(UserSession)
            .where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            )
            .values(
                revoked_at=now
            )
        )

        db.execute(
            update(RefreshToken)
            .where(
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(
                revoked_at=now
            )
        )

        db.flush()

        # Caller commits revocation and audit together.
        return result.rowcount or 0

    except Exception:
        db.rollback()
        raise


# --------------------------------------------------
# LIST USER SESSIONS
# --------------------------------------------------

def list_user_sessions(
    db: Session,
    user_id: str,
) -> list[dict]:

    sessions = db.scalars(
        select(UserSession)
        .where(
            UserSession.user_id == user_id
        )
        .order_by(
            UserSession.created_at.desc()
        )
    ).all()

    now = utc_now()

    result = []

    for session in sessions:

        expires_at = normalize_datetime(
            session.expires_at
        )

        if session.revoked_at is not None:
            session_status = "REVOKED"

        elif expires_at is None or expires_at <= now:
            session_status = "EXPIRED"

        else:
            session_status = "ACTIVE"

        result.append({
            "session_id": session.session_id,
            "device_name": session.device_name,
            "user_agent": session.user_agent,
            "ip_address": session.ip_address,
            "created_at": session.created_at,
            "last_seen_at": session.last_seen_at,
            "expires_at": session.expires_at,
            "revoked_at": session.revoked_at,
            "status": session_status,
        })

    return result


# --------------------------------------------------
# ACCESS TOKEN REVOCATION
# --------------------------------------------------

def revoke_access_token(
    db: Session,
    token: str,
    user_id: str,
) -> None:

    from backend.core.security import (
        decode_access_token,
    )

    payload = decode_access_token(token)

    if payload["sub"] != user_id:
        raise ValueError(
            "Token user mismatch"
        )

    jti = payload["jti"]

    if db.get(RevokedToken, jti):
        return

    revoked_token = RevokedToken(
        jti=jti,
        user_id=user_id,
        expires_at=datetime.fromtimestamp(
            payload["exp"],
            tz=timezone.utc,
        ),
    )

    db.add(revoked_token)
    db.flush()

    # Caller commits access-token revocation
    # together with the logout audit event.


# --------------------------------------------------
# CHECK ACCESS TOKEN REVOCATION
# --------------------------------------------------

def is_token_revoked(
    db: Session,
    jti: str,
) -> bool:

    return (
        db.get(RevokedToken, jti) is not None
    )


# --------------------------------------------------
# CLEANUP EXPIRED REFRESH TOKENS
# --------------------------------------------------

def cleanup_expired_refresh_tokens(
    db: Session,
) -> int:

    try:
        result = db.execute(
            delete(RefreshToken).where(
                RefreshToken.expires_at < utc_now()
            )
        )

        db.commit()

        return result.rowcount or 0

    except Exception:
        db.rollback()
        raise


# --------------------------------------------------
# CLEANUP EXPIRED REVOKED ACCESS TOKENS
# --------------------------------------------------

def cleanup_expired_revoked_tokens(
    db: Session,
) -> int:

    try:
        result = db.execute(
            delete(RevokedToken).where(
                RevokedToken.expires_at < utc_now()
            )
        )

        db.commit()

        return result.rowcount or 0

    except Exception:
        db.rollback()
        raise
