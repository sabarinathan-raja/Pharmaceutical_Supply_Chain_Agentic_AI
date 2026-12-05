
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.api import events


client = TestClient(app)

VALID_EVENT = {
    "eventID": "EVENT-API-001",
    "type": "ObjectEvent",
    "eventTime": "2026-12-01T10:00:00Z",
    "bizStep": "shipping",
}

HEADERS = {
    "X-Partner-ID": "PARTNER-001",
    "X-Event-Version": "2.0",
}


def test_epcis_single_event_accepted(monkeypatch):
    received_data = {}

    def fake_receive_event(**kwargs):
        received_data.update(kwargs)

        return {
            "status": "ACCEPTED",
            "idempotency_key": "test-key-001",
        }

    def fake_process_inbox_event(idempotency_key):
        return {
            "status": "COMPLETED",
            "idempotency_key": idempotency_key,
        }

    monkeypatch.setattr(
        events, "receive_event", fake_receive_event
    )
    monkeypatch.setattr(
        events, "process_inbox_event", fake_process_inbox_event
    )

    response = client.post(
        "/api/v1/events/epcis",
        headers=HEADERS,
        json=VALID_EVENT,
    )

    assert response.status_code == 202

    data = response.json()

    assert data["ingestion"]["status"] == "ACCEPTED"
    assert data["processing"]["status"] == "COMPLETED"

    assert received_data["partner_id"] == "PARTNER-001"
    assert received_data["event_id"] == "EVENT-API-001"


def test_epcis_duplicate_event_received(monkeypatch):
    """
    A duplicate event in RECEIVED state must be identified
    as recovery pending, not silently reported as SKIPPED.
    """

    def fake_receive_event(**kwargs):
        return {
            "status": "DUPLICATE",
            "idempotency_key": "test-key-001",
        }

    def fake_get_inbox_event(idempotency_key):
        assert idempotency_key == "test-key-001"

        return {
            "idempotency_key": idempotency_key,
            "status": "RECEIVED",
            "retry_count": 0,
            "fencing_token": 0,
            "lease_expires_at": None,
        }

    def unexpected_processing(*args, **kwargs):
        pytest.fail(
            "Duplicate event must not be processed directly"
        )

    monkeypatch.setattr(
        events, "receive_event", fake_receive_event
    )
    monkeypatch.setattr(
        events, "get_inbox_event", fake_get_inbox_event
    )
    monkeypatch.setattr(
        events, "process_inbox_event", unexpected_processing
    )

    response = client.post(
        "/api/v1/events/epcis",
        headers=HEADERS,
        json=VALID_EVENT,
    )

    assert response.status_code == 202

    data = response.json()

    assert data["status"] == "DUPLICATE"
    assert data["processing"]["status"] == "RECOVERY_PENDING"
    assert data["processing"]["existing_status"] == "RECEIVED"


def test_epcis_duplicate_completed_event(monkeypatch):
    """
    A completed duplicate must never be processed again.
    """

    monkeypatch.setattr(
        events,
        "receive_event",
        lambda **kwargs: {
            "status": "DUPLICATE",
            "idempotency_key": "completed-key",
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
            "COMPLETED duplicate must not be processed again"
        )

    monkeypatch.setattr(
        events, "process_inbox_event", unexpected_processing
    )

    response = client.post(
        "/api/v1/events/epcis",
        headers=HEADERS,
        json=VALID_EVENT,
    )

    assert response.status_code == 202

    data = response.json()

    assert data["status"] == "DUPLICATE"
    assert data["processing"]["status"] == "ALREADY_COMPLETED"


def test_epcis_duplicate_retry_pending(monkeypatch):
    monkeypatch.setattr(
        events,
        "receive_event",
        lambda **kwargs: {
            "status": "DUPLICATE",
            "idempotency_key": "retry-key",
        },
    )

    monkeypatch.setattr(
        events,
        "get_inbox_event",
        lambda key: {
            "idempotency_key": key,
            "status": "RETRY_PENDING",
            "retry_count": 1,
            "fencing_token": 1,
            "lease_expires_at": None,
        },
    )

    response = client.post(
        "/api/v1/events/epcis",
        headers=HEADERS,
        json=VALID_EVENT,
    )

    assert response.status_code == 202
    assert response.json()["processing"]["status"] == "RETRY_PENDING"


def test_epcis_duplicate_missing_inbox_record(monkeypatch):
    monkeypatch.setattr(
        events,
        "receive_event",
        lambda **kwargs: {
            "status": "DUPLICATE",
            "idempotency_key": "missing-key",
        },
    )

    monkeypatch.setattr(
        events, "get_inbox_event", lambda key: None
    )

    response = client.post(
        "/api/v1/events/epcis",
        headers=HEADERS,
        json=VALID_EVENT,
    )

    assert response.status_code == 500


def test_epcis_single_event_quarantined(monkeypatch):

    def fake_receive_event(**kwargs):
        return {
            "status": "ACCEPTED",
            "idempotency_key": "test-quarantine-001",
        }

    def fake_process_inbox_event(idempotency_key):
        return {
            "status": "QUARANTINED",
            "reason": "EPCIS_PAYLOAD_CONFLICT",
            "idempotency_key": idempotency_key,
            "retry_count": 0,
        }

    monkeypatch.setattr(
        events, "receive_event", fake_receive_event
    )
    monkeypatch.setattr(
        events, "process_inbox_event", fake_process_inbox_event
    )

    response = client.post(
        "/api/v1/events/epcis",
        headers=HEADERS,
        json=VALID_EVENT,
    )

    assert response.status_code == 409

    detail = response.json()["detail"]

    assert detail["status"] == "QUARANTINED"
    assert detail["processing"]["reason"] == "EPCIS_PAYLOAD_CONFLICT"
    assert detail["processing"]["retry_count"] == 0


def test_epcis_missing_event_id():

    payload = {
        "type": "ObjectEvent",
        "eventTime": "2026-12-01T10:00:00Z",
    }

    response = client.post(
        "/api/v1/events/epcis",
        headers=HEADERS,
        json=payload,
    )

    assert response.status_code == 422


def test_epcis_invalid_json():

    response = client.post(
        "/api/v1/events/epcis",
        headers=HEADERS,
        content=b"{invalid-json",
    )

    assert response.status_code == 400


def test_epcis_missing_partner_header():

    response = client.post(
        "/api/v1/events/epcis",
        headers={
            "X-Event-Version": "2.0",
        },
        json=VALID_EVENT,
    )

    assert response.status_code == 422
