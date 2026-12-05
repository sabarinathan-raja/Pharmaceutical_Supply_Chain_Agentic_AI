
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from urllib.parse import parse_qs
from pydantic import ValidationError
from backend.database.connection import get_db
from backend.core.rate_limit import limiter
from backend.core.security import (
    create_access_token,
    get_current_user,
    ACCESS_TOKEN_EXPIRE_MINUTES,
    decode_access_token,
)

from backend.domain.services.auth_service import (
    register_user,
    authenticate_user,
)

from backend.domain.services.audit_service import (
    record_authentication_event,
)

from backend.domain.services.token_service import (
    create_user_session,
    create_refresh_token,
    rotate_refresh_token,
    revoke_access_token,
    list_user_sessions,
    revoke_user_session,
    revoke_all_user_sessions,
    RefreshTokenError,
)

from backend.schemas.auth import (
    RegisterRequest,
    LoginRequest,
    UserResponse,
    TokenResponse,
    RefreshTokenRequest,
    LogoutResponse,
    SessionListResponse,
    SessionRevokeResponse,
)


router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Authentication"],
)

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/login"
)


def get_client_ip(request: Request) -> str | None:
    if request.client:
        return request.client.host
    return None


def write_auth_audit(
    db: Session,
    actor: str,
    action: str,
    details: dict | None = None,
) -> None:
    record_authentication_event(
        db=db,
        actor=actor,
        action=action,
        details=details,
    )


# 1. USER REGISTRATION
@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("3/minute")
def register(
    request: Request,
    response: Response,
    payload: RegisterRequest,
    db: Session = Depends(get_db),
):
    try:
        return register_user(
            db=db,
            email=str(payload.email),
            full_name=payload.full_name,
            password=payload.password,
        )
    except ValueError as exc:
        message = str(exc)

        code = (
            status.HTTP_409_CONFLICT
            if message == "Email already registered"
            else status.HTTP_422_UNPROCESSABLE_ENTITY
        )

        raise HTTPException(
            status_code=code,
            detail=message,
        ) from exc


# 2. USER LOGIN + DEVICE SESSION

@router.post(
    "/login",
    response_model=TokenResponse,
)
@limiter.limit("5/minute")
async def login(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    # Support both JSON and OAuth2 form login.
    content_type = request.headers.get(
        "content-type", ""
    ).lower()

    try:
        if "application/json" in content_type:
            body = await request.json()

            payload = LoginRequest.model_validate(body)

            email = str(payload.email)
            password = payload.password

        elif (
            "application/x-www-form-urlencoded"
            in content_type
        ):
            raw_body = (
                await request.body()
            ).decode("utf-8")

            form_data = parse_qs(
                raw_body,
                keep_blank_values=True,
            )

            username = form_data.get(
                "username", [""]
            )[0]

            password = form_data.get(
                "password", [""]
            )[0]

            if not username or not password:
                raise HTTPException(
                    status_code=422,
                    detail="Username and password are required",
                )

            # OAuth2 username carries the email address.
            payload = LoginRequest.model_validate({
                "email": username,
                "password": password,
            })

            email = str(payload.email)

        else:
            raise HTTPException(
                status_code=415,
                detail="Unsupported login content type",
            )

    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.errors(),
        ) from exc

    except HTTPException:
        raise

    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid login request",
        ) from exc

    user = authenticate_user(
        db=db,
        email=email,
        password=password,
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_session = create_user_session(
            db=db,
            user_id=user.user_id,
            device_name=request.headers.get(
                "x-device-name",
                "Unknown Device",
            ),
            user_agent=request.headers.get("user-agent"),
            ip_address=get_client_ip(request),
        )

        refresh_token = create_refresh_token(
            db=db,
            user_id=user.user_id,
            session_id=user_session.session_id,
        )

        db.commit()

        access_token = create_access_token(
            user_id=user.user_id,
            session_id=user_session.session_id,
        )

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        }

    except Exception:
        db.rollback()
        raise

# 3. REFRESH TOKEN ROTATION + AUDIT
@router.post(
    "/refresh",
    response_model=TokenResponse,
)
@limiter.limit("10/minute")
def refresh(
    request: Request,
    response: Response,
    payload: RefreshTokenRequest,
    db: Session = Depends(get_db),
):
    try:
        result = rotate_refresh_token(
            db=db,
            raw_token=payload.refresh_token,
        )

        user_id = result["user_id"]

        access_token = create_access_token(
            user_id=user_id,
            session_id=result["session_id"],
        )

        write_auth_audit(
            db=db,
            actor=user_id,
            action="AUTH_TOKEN_REFRESH_SUCCESS",
            details={"result": "SUCCESS"},
        )

        db.commit()

        return {
            "access_token": access_token,
            "refresh_token": result["refresh_token"],
            "token_type": "bearer",
            "expires_in": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        }

    except RefreshTokenError as exc:
        db.rollback()

        try:
            write_auth_audit(
                db=db,
                actor="UNKNOWN",
                action="AUTH_TOKEN_REFRESH_FAILED",
                details={"reason": "INVALID_OR_REUSED_REFRESH_TOKEN"},
            )
            db.commit()
        except Exception:
            db.rollback()

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or reused refresh token",
        ) from exc

    except Exception:
        db.rollback()
        raise


# 4. CURRENT USER PROFILE
@router.get(
    "/me",
    response_model=UserResponse,
)
def get_profile(
    current_user=Depends(get_current_user),
):
    return current_user


# 5. LOGOUT CURRENT DEVICE SESSION + AUDIT
@router.post(
    "/logout",
    response_model=LogoutResponse,
)
def logout(
    token: str = Depends(oauth2_scheme),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        token_payload = decode_access_token(token)
        session_id = token_payload["sid"]

        revoked = revoke_user_session(
            db=db,
            user_id=current_user.user_id,
            session_id=session_id,
        )

        if not revoked:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

        revoke_access_token(
            db=db,
            token=token,
            user_id=current_user.user_id,
        )

        write_auth_audit(
            db=db,
            actor=current_user.user_id,
            action="AUTH_LOGOUT_SUCCESS",
            details={"session_id": session_id},
        )

        db.commit()

        return {
            "message": "Successfully logged out from this device"
        }

    except HTTPException:
        raise
    except (ValueError, RefreshTokenError) as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid logout request",
        ) from exc
    except Exception:
        db.rollback()
        raise


# 6. LIST ALL DEVICE SESSIONS
@router.get(
    "/sessions",
    response_model=SessionListResponse,
)
def get_sessions(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sessions = list_user_sessions(
        db=db,
        user_id=current_user.user_id,
    )

    return {
        "sessions": sessions,
        "total": len(sessions),
    }


# 7. REVOKE ONE DEVICE SESSION + AUDIT
@router.delete(
    "/sessions/{session_id}",
    response_model=SessionRevokeResponse,
)
def revoke_session(
    session_id: str,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        revoked = revoke_user_session(
            db=db,
            user_id=current_user.user_id,
            session_id=session_id,
        )

        if not revoked:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

        write_auth_audit(
            db=db,
            actor=current_user.user_id,
            action="AUTH_SESSION_REVOKED",
            details={"session_id": session_id},
        )

        db.commit()

        return {
            "message": "Session revoked successfully",
            "session_id": session_id,
        }

    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise


# 8. REVOKE ALL DEVICE SESSIONS + AUDIT
@router.delete(
    "/sessions",
    response_model=SessionRevokeResponse,
)
def revoke_all_sessions(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        count = revoke_all_user_sessions(
            db=db,
            user_id=current_user.user_id,
        )

        write_auth_audit(
            db=db,
            actor=current_user.user_id,
            action="AUTH_ALL_SESSIONS_REVOKED",
            details={"revoked_session_count": count},
        )

        db.commit()

        return {
            "message": f"Successfully revoked {count} sessions",
            "session_id": None,
        }

    except Exception:
        db.rollback()
        raise
