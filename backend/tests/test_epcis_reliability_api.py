
import pytest

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base, get_db
from backend.database import models
from backend.main import app
from backend.api import events as events_api



@pytest.fixture
def client():
    from backend.database import models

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

    try:
        with TestClient(app) as test_client:

            register_response = test_client.post(
                "/api/v1/auth/register",
                json={
                    "email": "reliability@example.com",
                    "full_name": "Reliability Test User",
                    "password": "SecurePassword123!",
                },
            )

            assert register_response.status_code == 201, (
                register_response.text
            )

            # Assign privileged role only inside the isolated test database.
            db = TestSession()
            try:
                user = (
                    db.query(models.User)
                    .filter_by(email="reliability@example.com")
                    .first()
                )

                assert user is not None

                user.role = "INTEGRATION_ADMIN"
                db.commit()
            finally:
                db.close()

            login_response = test_client.post(
                "/api/v1/auth/login",
                json={
                    "email": "reliability@example.com",
                    "password": "SecurePassword123!",
                },
            )

            assert login_response.status_code == 200, (
                login_response.text
            )

            token = login_response.json()["access_token"]

            test_client.headers.update({
                "Authorization": f"Bearer {token}"
            })

            yield test_client

    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()



# 1. DLQ LIST

def test_dlq_list_success(client, monkeypatch):
    events = [{"dlq_id": "DLQ-001"}, {"dlq_id": "DLQ-002"}]

    monkeypatch.setattr(
        events_api, "get_dlq_events", lambda: events
    )

    response = client.get("/api/v1/events/dlq")

    assert response.status_code == 200
    assert response.json()["count"] == 2
    assert response.json()["events"] == events


def test_dlq_list_failure(client, monkeypatch):
    def fail():
        raise RuntimeError("Database error")

    monkeypatch.setattr(events_api, "get_dlq_events", fail)

    response = client.get("/api/v1/events/dlq")

    assert response.status_code == 500


# 2. DLQ REPLAY

def test_dlq_replay_success(client, monkeypatch):
    expected = {
        "status": "SUCCESS",
        "dlq_id": "DLQ-001",
    }

    monkeypatch.setattr(
        events_api,
        "process_dlq_event",
        lambda dlq_id: expected,
    )

    response = client.post(
        "/api/v1/events/replay",
        json={"dlq_id": "DLQ-001"},
    )

    assert response.status_code == 200
    assert response.json() == expected


def test_dlq_replay_not_found(client, monkeypatch):
    def fail(dlq_id):
        raise ValueError("DLQ event not found")

    monkeypatch.setattr(
        events_api, "process_dlq_event", fail
    )

    response = client.post(
        "/api/v1/events/replay",
        json={"dlq_id": "DLQ-999"},
    )

    assert response.status_code == 404


def test_dlq_replay_internal_error(client, monkeypatch):
    def fail(dlq_id):
        raise RuntimeError("Replay failed")

    monkeypatch.setattr(
        events_api, "process_dlq_event", fail
    )

    response = client.post(
        "/api/v1/events/replay",
        json={"dlq_id": "DLQ-001"},
    )

    assert response.status_code == 500


# 3. RETRY

def test_retry_success(client, monkeypatch):
    expected = {
        "status": "COMPLETED",
        "claimed_count": 2,
        "results": [],
    }

    monkeypatch.setattr(
        events_api,
        "process_pending_retries",
        lambda limit: expected,
    )

    response = client.post(
        "/api/v1/events/retry?limit=10"
    )

    assert response.status_code == 200
    assert response.json() == expected


def test_retry_invalid_limit(client, monkeypatch):
    def fail(limit):
        raise ValueError("Invalid retry limit")

    monkeypatch.setattr(
        events_api, "process_pending_retries", fail
    )

    response = client.post(
        "/api/v1/events/retry?limit=0"
    )

    assert response.status_code == 400


def test_retry_internal_error(client, monkeypatch):
    def fail(limit):
        raise RuntimeError("Worker unavailable")

    monkeypatch.setattr(
        events_api, "process_pending_retries", fail
    )

    response = client.post("/api/v1/events/retry")

    assert response.status_code == 500


# 4. EXPIRED LEASE RECOVERY

def test_recovery_success(client, monkeypatch):
    expected = {
        "status": "COMPLETED",
        "recovered_count": 2,
    }

    monkeypatch.setattr(
        events_api,
        "recover_expired_processing_events",
        lambda limit: expected,
    )

    response = client.post(
        "/api/v1/events/recover-expired?limit=10"
    )

    assert response.status_code == 200
    assert response.json() == expected


def test_recovery_invalid_limit(client, monkeypatch):
    def fail(limit):
        raise ValueError("Invalid recovery limit")

    monkeypatch.setattr(
        events_api,
        "recover_expired_processing_events",
        fail,
    )

    response = client.post(
        "/api/v1/events/recover-expired?limit=0"
    )

    assert response.status_code == 400


def test_recovery_internal_error(client, monkeypatch):
    def fail(limit):
        raise RuntimeError("Recovery unavailable")

    monkeypatch.setattr(
        events_api,
        "recover_expired_processing_events",
        fail,
    )

    response = client.post(
        "/api/v1/events/recover-expired"
    )

    assert response.status_code == 500
