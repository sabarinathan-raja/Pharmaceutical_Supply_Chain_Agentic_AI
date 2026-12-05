
import pytest

from backend.agents import a02_adapter


class DummySession:
    """Mock database session for adapter tests."""

    def close(self):
        pass


@pytest.fixture
def mock_db(monkeypatch):
    monkeypatch.setattr(
        a02_adapter,
        "SessionLocal",
        lambda: DummySession(),
    )


def valid_payload():
    return {
        "workflow_id": "WF-TEST-001",
        "case_id": "CASE-TEST-001",
        "context": {
            "product_data": {
                "gtin": "01234567890128",
                "serial_number": "SERIAL-001",
                "batch_number": "BATCH-001",
                "expiry_date": "2027-12-31",
            },
            "normalized_events": [
                {
                    "event_type": "OBJECT",
                    "epc_list": [
                        "urn:epc:id:sgtin:0614141.112345.400"
                    ],
                }
            ],
        },
    }


# ==========================================
# TEST 1 - SUCCESSFUL IDENTITY
# ==========================================

def test_a02_adapter_success(mock_db, monkeypatch):

    def fake_identify_product(event, db):

        assert event["gtin"] == "01234567890128"
        assert event["serial_number"] == "SERIAL-001"
        assert event["batch_number"] == "BATCH-001"
        assert event["expiry_date"] == "2027-12-31"

        return {
            "status": "IDENTITY_RESOLVED",
            "product_name": "Test Medicine",
            "gtin": event["gtin"],
            "serial_number": event["serial_number"],
            "findings": [],
            "reason_codes": [],
        }

    monkeypatch.setattr(
        a02_adapter,
        "identify_product",
        fake_identify_product,
    )

    result = a02_adapter.run(valid_payload())

    assert result["status"] == "COMPLETED"
    assert result["confidence"] == 0.95
    assert result["details"]["identity_status"] == "IDENTITY_RESOLVED"


# ==========================================
# TEST 2 - MISSING REQUIRED DATA
# ==========================================

def test_a02_adapter_missing_data(monkeypatch):

    payload = valid_payload()

    payload["context"]["product_data"]["batch_number"] = None

    result = a02_adapter.run(payload)

    assert result["status"] == "REVIEW_REQUIRED"
    assert "batch_number" in result["missing_data"]


# ==========================================
# TEST 3 - IDENTITY REVIEW REQUIRED
# ==========================================

def test_a02_adapter_review_required(mock_db, monkeypatch):

    def fake_identify_product(event, db):

        return {
            "status": "REVIEW_REQUIRED",
            "findings": [
                "Batch not found for this product"
            ],
            "reason_codes": [
                "UNKNOWN_BATCH"
            ],
        }

    monkeypatch.setattr(
        a02_adapter,
        "identify_product",
        fake_identify_product,
    )

    result = a02_adapter.run(valid_payload())

    assert result["status"] == "REVIEW_REQUIRED"
    assert "UNKNOWN_BATCH" in result["reason_codes"]
    assert len(result["findings"]) == 1


# ==========================================
# TEST 4 - EPC IDENTIFIER PASSING
# ==========================================

def test_a02_adapter_passes_epc_identifiers(
    mock_db,
    monkeypatch,
):

    captured = {}

    def fake_identify_product(event, db):

        captured.update(event)

        return {
            "status": "IDENTITY_RESOLVED",
            "findings": [],
            "reason_codes": [],
        }

    monkeypatch.setattr(
        a02_adapter,
        "identify_product",
        fake_identify_product,
    )

    result = a02_adapter.run(valid_payload())

    assert result["status"] == "COMPLETED"

    assert "epc_list" in captured

    assert len(captured["epc_list"]) == 1

    assert captured["epc_list"][0].startswith(
        "urn:epc:id:sgtin:"
    )


# ==========================================
# TEST 5 - IDENTITY AGENT FAILURE
# ==========================================

def test_a02_adapter_agent_failure(mock_db, monkeypatch):

    def fake_identify_product(event, db):
        raise RuntimeError("Simulated identity failure")

    monkeypatch.setattr(
        a02_adapter,
        "identify_product",
        fake_identify_product,
    )

    result = a02_adapter.run(valid_payload())

    assert result["status"] == "FAILED"

    assert "IDENTITY_AGENT_ERROR" in result["reason_codes"]
