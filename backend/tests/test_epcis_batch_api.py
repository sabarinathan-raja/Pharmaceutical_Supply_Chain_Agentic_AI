
import pytest

from fastapi.testclient import TestClient

from backend.main import app
from backend.api import events


client = TestClient(app)

HEADERS = {
    "X-Partner-ID": "PARTNER-001",
    "X-Event-Version": "2.0",
}

VALID_BATCH = {
    "epcisBody": {
        "eventList": [
            {
                "eventID": "BATCH-EVENT-001",
                "type": "ObjectEvent",
            },
            {
                "eventID": "BATCH-EVENT-002",
                "type": "ObjectEvent",
            },
        ]
    }
}


def test_batch_ingestion_accepted(monkeypatch):

    def fake_receive_event(**kwargs):
        return {
            "status": "ACCEPTED",
            "idempotency_key": "batch-test-key-001",
        }

    def fake_process_event(key):
        return {
            "status": "COMPLETED",
            "idempotency_key": key,
        }

    monkeypatch.setattr(
        events,
        "receive_event",
        fake_receive_event,
    )

    monkeypatch.setattr(
        events,
        "process_inbox_event",
        fake_process_event,
    )

    response = client.post(
        "/api/v1/events/epcis/batch",
        headers=HEADERS,
        json=VALID_BATCH,
    )

    assert response.status_code == 202

    data = response.json()

    assert data["event_count"] == 2
    assert data["ingestion"]["status"] == "ACCEPTED"
    assert data["processing"]["status"] == "COMPLETED"


def test_duplicate_batch_not_processed(monkeypatch):
    """
    Duplicate batch in RECEIVED state must be marked
    RECOVERY_PENDING and must not be processed directly.
    """

    def fake_receive_event(**kwargs):
        return {
            "status": "DUPLICATE",
            "idempotency_key": "batch-test-key-001",
        }

    def fake_get_inbox_event(key):
        assert key == "batch-test-key-001"

        return {
            "idempotency_key": key,
            "status": "RECEIVED",
            "retry_count": 0,
            "fencing_token": 0,
            "lease_expires_at": None,
        }

    def unexpected_processing(*args, **kwargs):
        pytest.fail(
            "Duplicate batch must not be processed directly"
        )

    monkeypatch.setattr(
        events,
        "receive_event",
        fake_receive_event,
    )

    monkeypatch.setattr(
        events,
        "get_inbox_event",
        fake_get_inbox_event,
    )

    monkeypatch.setattr(
        events,
        "process_inbox_event",
        unexpected_processing,
    )

    response = client.post(
        "/api/v1/events/epcis/batch",
        headers=HEADERS,
        json=VALID_BATCH,
    )

    assert response.status_code == 202

    data = response.json()

    assert data["status"] == "DUPLICATE"
    assert data["event_count"] == 2
    assert data["ingestion"]["status"] == "DUPLICATE"
    assert data["processing"]["status"] == "RECOVERY_PENDING"
    assert data["processing"]["existing_status"] == "RECEIVED"


def test_duplicate_completed_batch_not_processed(monkeypatch):

    monkeypatch.setattr(
        events,
        "receive_event",
        lambda **kwargs: {
            "status": "DUPLICATE",
            "idempotency_key": "batch-completed-key",
        },
    )

    monkeypatch.setattr(
        events,
        "get_inbox_event",
        lambda key: {
            "idempotency_key": key,
            "status": "COMPLETED",
            "retry_count": 0,
            "fencing_token": 1,
            "lease_expires_at": None,
        },
    )

    def unexpected_processing(*args, **kwargs):
        pytest.fail(
            "Completed duplicate batch must not be processed again"
        )

    monkeypatch.setattr(
        events,
        "process_inbox_event",
        unexpected_processing,
    )

    response = client.post(
        "/api/v1/events/epcis/batch",
        headers=HEADERS,
        json=VALID_BATCH,
    )

    assert response.status_code == 202

    data = response.json()

    assert data["processing"]["status"] == "ALREADY_COMPLETED"


def test_batch_quarantined_returns_409(monkeypatch):

    def fake_receive_event(**kwargs):
        return {
            "status": "ACCEPTED",
            "idempotency_key": "batch-quarantine-key-001",
        }

    def fake_process_event(key):
        return {
            "status": "QUARANTINED",
            "reason": "EPCIS_PAYLOAD_CONFLICT",
            "idempotency_key": key,
            "retry_count": 0,
        }

    monkeypatch.setattr(
        events,
        "receive_event",
        fake_receive_event,
    )

    monkeypatch.setattr(
        events,
        "process_inbox_event",
        fake_process_event,
    )

    response = client.post(
        "/api/v1/events/epcis/batch",
        headers=HEADERS,
        json=VALID_BATCH,
    )

    assert response.status_code == 409

    detail = response.json()["detail"]

    assert detail["status"] == "QUARANTINED"
    assert detail["batch_id"]
    assert detail["processing"]["reason"] == "EPCIS_PAYLOAD_CONFLICT"
    assert detail["processing"]["retry_count"] == 0


def test_batch_duplicate_event_ids_rejected():

    invalid_batch = {
        "epcisBody": {
            "eventList": [
                {"eventID": "DUP-001"},
                {"eventID": "DUP-001"},
            ]
        }
    }

    response = client.post(
        "/api/v1/events/epcis/batch",
        headers=HEADERS,
        json=invalid_batch,
    )

    assert response.status_code == 422
    assert "Duplicate event ID" in response.json()["detail"]


def test_empty_batch_rejected():

    response = client.post(
        "/api/v1/events/epcis/batch",
        headers=HEADERS,
        json={
            "epcisBody": {
                "eventList": []
            }
        },
    )

    assert response.status_code == 422


def test_batch_missing_partner_header():

    response = client.post(
        "/api/v1/events/epcis/batch",
        json=VALID_BATCH,
    )

    assert response.status_code == 422
