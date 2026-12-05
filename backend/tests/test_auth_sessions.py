
import pytest
pytestmark = pytest.mark.usefixtures("reset_test_rate_limits")
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base, get_db
from backend.database import models
from backend.main import app


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestSession = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def create_user(client, email):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": "Session Test User",
            "password": "SecurePassword123!",
        },
    )
    assert response.status_code == 201


def login(client, email):
    response = client.post(
        "/api/v1/auth/login",
        json={
            "email": email,
            "password": "SecurePassword123!",
        },
    )

    assert response.status_code == 200
    return response.json()


def auth_headers(access_token):
    return {"Authorization": f"Bearer {access_token}"}


def test_list_user_sessions(client):
    create_user(client, "session1@example.com")
    tokens = login(client, "session1@example.com")

    response = client.get(
        "/api/v1/auth/sessions",
        headers=auth_headers(tokens["access_token"]),
    )

    assert response.status_code == 200

    data = response.json()
    assert data["total"] == 1
    assert len(data["sessions"]) == 1
    assert data["sessions"][0]["status"] == "ACTIVE"


def test_multiple_device_sessions(client):
    create_user(client, "multi@example.com")

    first_login = login(client, "multi@example.com")
    login(client, "multi@example.com")

    response = client.get(
        "/api/v1/auth/sessions",
        headers=auth_headers(first_login["access_token"]),
    )

    assert response.status_code == 200
    assert response.json()["total"] == 2


def test_revoke_single_session(client):
    create_user(client, "revoke@example.com")

    first_login = login(client, "revoke@example.com")
    second_login = login(client, "revoke@example.com")

    headers = auth_headers(first_login["access_token"])

    sessions_response = client.get(
        "/api/v1/auth/sessions",
        headers=headers,
    )
    assert sessions_response.status_code == 200

    sessions = sessions_response.json()["sessions"]
    assert len(sessions) == 2

    # Find the session belonging to the first login.
    # Login creates a new session for each access token.
    from backend.core.security import decode_access_token

    first_payload = decode_access_token(first_login["access_token"])
    session_id = first_payload["sid"]

    revoke_response = client.delete(
        f"/api/v1/auth/sessions/{session_id}",
        headers=headers,
    )

    assert revoke_response.status_code == 200

    # Revoked session's access token must no longer work.
    old_session_response = client.get(
        "/api/v1/auth/sessions",
        headers=headers,
    )
    assert old_session_response.status_code == 401

    # The other device session must remain active.
    second_session_response = client.get(
        "/api/v1/auth/sessions",
        headers=auth_headers(second_login["access_token"]),
    )

    assert second_session_response.status_code == 200

    updated_sessions = second_session_response.json()["sessions"]
    statuses = [session["status"] for session in updated_sessions]

    assert statuses.count("REVOKED") == 1
    assert statuses.count("ACTIVE") == 1

    # The revoked session's refresh token must also be rejected.
    revoked_refresh_response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": first_login["refresh_token"]},
    )
    assert revoked_refresh_response.status_code == 401

    # The other session's refresh token should still work.
    active_refresh_response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": second_login["refresh_token"]},
    )
    assert active_refresh_response.status_code == 200


def test_cannot_revoke_another_users_session(client):
    create_user(client, "owner@example.com")
    owner_login = login(client, "owner@example.com")

    create_user(client, "other@example.com")
    other_login = login(client, "other@example.com")

    from backend.core.security import decode_access_token

    other_payload = decode_access_token(other_login["access_token"])
    other_session_id = other_payload["sid"]

    response = client.delete(
        f"/api/v1/auth/sessions/{other_session_id}",
        headers=auth_headers(owner_login["access_token"]),
    )

    assert response.status_code == 404

    # Other user's session must remain active.
    other_sessions_response = client.get(
        "/api/v1/auth/sessions",
        headers=auth_headers(other_login["access_token"]),
    )

    assert other_sessions_response.status_code == 200
    assert other_sessions_response.json()["sessions"][0]["status"] == "ACTIVE"


def test_revoke_all_sessions(client):
    create_user(client, "all@example.com")

    first_login = login(client, "all@example.com")
    login(client, "all@example.com")
    login(client, "all@example.com")

    response = client.delete(
        "/api/v1/auth/sessions",
        headers=auth_headers(first_login["access_token"]),
    )

    assert response.status_code == 200

    # Revoke-all invalidates every existing access token.
    old_token_response = client.get(
        "/api/v1/auth/sessions",
        headers=auth_headers(first_login["access_token"]),
    )

    assert old_token_response.status_code == 401

    # A new login creates a fresh active session.
    new_login = login(client, "all@example.com")

    sessions_response = client.get(
        "/api/v1/auth/sessions",
        headers=auth_headers(new_login["access_token"]),
    )

    assert sessions_response.status_code == 200

    statuses = [
        session["status"]
        for session in sessions_response.json()["sessions"]
    ]

    assert statuses.count("REVOKED") == 3
    assert statuses.count("ACTIVE") == 1


def test_sessions_require_authentication(client):
    response = client.get("/api/v1/auth/sessions")
    assert response.status_code == 401
