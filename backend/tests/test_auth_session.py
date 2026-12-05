
import pytest
pytestmark = pytest.mark.usefixtures("reset_test_rate_limits")
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.database.connection import Base, get_db


# --------------------------------------------------
# TEST DATABASE
# --------------------------------------------------

TEST_DATABASE_URL = "sqlite://"

engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


@pytest.fixture
def client():
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


# --------------------------------------------------
# HELPER FUNCTIONS
# --------------------------------------------------

def register_and_login(client):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "sessiontest@example.com",
            "full_name": "Session Test User",
            "password": "SecurePassword123!",
        },
    )

    assert register_response.status_code == 201

    login_response = client.post(
        "/api/v1/auth/login",
        json={
            "email": "sessiontest@example.com",
            "password": "SecurePassword123!",
        },
    )

    assert login_response.status_code == 200

    return login_response.json()


def auth_headers(access_token):
    return {
        "Authorization": f"Bearer {access_token}"
    }


# --------------------------------------------------
# TEST 1: LOGIN RETURNS BOTH TOKENS
# --------------------------------------------------

def test_login_returns_access_and_refresh_tokens(client):
    tokens = register_and_login(client)

    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] > 0


# --------------------------------------------------
# TEST 2: ACCESS TOKEN PROFILE
# --------------------------------------------------

def test_authenticated_user_profile(client):
    tokens = register_and_login(client)

    response = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(tokens["access_token"]),
    )

    assert response.status_code == 200
    assert response.json()["email"] == "sessiontest@example.com"


# --------------------------------------------------
# TEST 3: SESSION CREATION
# --------------------------------------------------

def test_login_creates_device_session(client):
    tokens = register_and_login(client)

    response = client.get(
        "/api/v1/auth/sessions",
        headers=auth_headers(tokens["access_token"]),
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1

    session = response.json()["sessions"][0]

    assert session["session_id"]
    assert session["status"] == "ACTIVE"


# --------------------------------------------------
# TEST 4: REFRESH TOKEN ROTATION
# --------------------------------------------------

def test_refresh_token_rotation(client):
    tokens = register_and_login(client)

    response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )

    assert response.status_code == 200

    new_tokens = response.json()

    assert new_tokens["access_token"]
    assert new_tokens["refresh_token"]
    assert new_tokens["refresh_token"] != tokens["refresh_token"]


# --------------------------------------------------
# TEST 5: OLD REFRESH TOKEN REUSE
# --------------------------------------------------

def test_old_refresh_token_reuse_is_rejected(client):
    tokens = register_and_login(client)

    first_refresh = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )

    assert first_refresh.status_code == 200

    second_refresh = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )

    assert second_refresh.status_code == 401


# --------------------------------------------------
# TEST 6: LOGOUT CURRENT DEVICE
# --------------------------------------------------

def test_logout_revokes_current_session(client):
    tokens = register_and_login(client)

    response = client.post(
        "/api/v1/auth/logout",
        headers=auth_headers(tokens["access_token"]),
    )

    assert response.status_code == 200

    profile_response = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(tokens["access_token"]),
    )

    assert profile_response.status_code == 401


# --------------------------------------------------
# TEST 7: REVOKE ONE DEVICE SESSION
# --------------------------------------------------

def test_revoke_one_device_session(client):
    tokens = register_and_login(client)

    session_response = client.get(
        "/api/v1/auth/sessions",
        headers=auth_headers(tokens["access_token"]),
    )

    session_id = session_response.json()["sessions"][0]["session_id"]

    response = client.delete(
        f"/api/v1/auth/sessions/{session_id}",
        headers=auth_headers(tokens["access_token"]),
    )

    assert response.status_code == 200

    profile_response = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(tokens["access_token"]),
    )

    assert profile_response.status_code == 401


# --------------------------------------------------
# TEST 8: REVOKE ALL DEVICE SESSIONS
# --------------------------------------------------

def test_revoke_all_device_sessions(client):
    tokens = register_and_login(client)

    response = client.delete(
        "/api/v1/auth/sessions",
        headers=auth_headers(tokens["access_token"]),
    )

    assert response.status_code == 200

    profile_response = client.get(
        "/api/v1/auth/me",
        headers=auth_headers(tokens["access_token"]),
    )

    assert profile_response.status_code == 401


# --------------------------------------------------
# TEST 9: INVALID REFRESH TOKEN
# --------------------------------------------------

def test_invalid_refresh_token(client):
    register_and_login(client)

    response = client.post(
        "/api/v1/auth/refresh",
        json={
            "refresh_token": "invalid-refresh-token-value-123456789"
        },
    )

    assert response.status_code == 401


# --------------------------------------------------
# TEST 10: SESSION LIST REQUIRES AUTHENTICATION
# --------------------------------------------------

def test_sessions_require_authentication(client):
    response = client.get("/api/v1/auth/sessions")

    assert response.status_code == 401
