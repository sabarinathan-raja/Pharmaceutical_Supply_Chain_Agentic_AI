from datetime import datetime
from pydantic import BaseModel, EmailStr, Field, ConfigDict


# User Registration
class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str
    password: str


# User Login
class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# User Response
class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    email: EmailStr
    full_name: str
    role: str
    is_active: bool


# Token Response
class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


# Refresh Token Request
class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(
        min_length=32,
        max_length=512,
    )


# Logout Response
class LogoutResponse(BaseModel):
    message: str
    detail: str | None = None


# Session Response
class SessionResponse(BaseModel):
    session_id: str
    device_name: str | None = None
    user_agent: str | None = None
    ip_address: str | None = None
    created_at: datetime
    last_seen_at: datetime | None = None
    expires_at: datetime
    revoked_at: datetime | None = None
    status: str

    model_config = ConfigDict(from_attributes=True)


class SessionListResponse(BaseModel):
    sessions: list[SessionResponse]
    total: int


class SessionRevokeResponse(BaseModel):
    message: str
    session_id: str | None = None