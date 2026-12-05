
import json

import pytest

from backend.domain.services import epcis_batch_consumer as batch_consumer
from backend.domain.services import epcis_consumer as epcis_consumer_module

def make_payload():
    return {
        "epcisBody": {
            "eventList": [
                {"eventID": "EVENT-001", "type": "ObjectEvent"},
                {"eventID": "EVENT-002", "type": "ObjectEvent"},
                {"eventID": "EVENT-003", "type": "ObjectEvent"},
            ]
        }
    }


def patch_consumer(monkeypatch, mock_function):
    monkeypatch.setattr(
        batch_consumer.epcis_consumer,
        "consume_and_persist",
        mock_function,
    )


# ==========================================
# TEST 1: ALL EVENTS SUCCESS
# ==========================================

def test_batch_all_events_success(monkeypatch):

    calls = []

    def mock_consume(**kwargs):
        event = json.loads(kwargs["raw_payload"])
        calls.append(event["eventID"])

        return {"status": "CREATED"}

    patch_consumer(monkeypatch, mock_consume)

    result = batch_consumer.consume_epcis_batch(
        json.dumps(make_payload()).encode(),
        partner_id="PARTNER-001",
    )

    assert result["status"] == "SUCCESS"
    assert result["total_events"] == 3
    assert result["successful_events"] == 3
    assert result["failed_events"] == 0
    assert len(calls) == 3


# ==========================================
# TEST 2: PARTIAL SUCCESS
# ==========================================

def test_batch_partial_success(monkeypatch):

    def mock_consume(**kwargs):
        event = json.loads(kwargs["raw_payload"])

        if event["eventID"] == "EVENT-002":
            raise ValueError("Simulated database failure")

        return {"status": "CREATED"}

    patch_consumer(monkeypatch, mock_consume)

    with pytest.raises(
        batch_consumer.EPCISBatchProcessingError
    ) as exc_info:

        batch_consumer.consume_epcis_batch(
            json.dumps(make_payload()).encode(),
            partner_id="PARTNER-001",
        )

    result = exc_info.value.result

    assert result["status"] == "PARTIAL_SUCCESS"
    assert result["total_events"] == 3
    assert result["successful_events"] == 2
    assert result["failed_events"] == 1
    assert result["errors"][0]["event_id"] == "EVENT-002"


# ==========================================
# TEST 3: ALL EVENTS FAILED
# ==========================================

def test_batch_all_events_failed(monkeypatch):

    def mock_consume(**kwargs):
        raise ValueError("Simulated processing failure")

    patch_consumer(monkeypatch, mock_consume)

    with pytest.raises(
        batch_consumer.EPCISBatchProcessingError
    ) as exc_info:

        batch_consumer.consume_epcis_batch(
            json.dumps(make_payload()).encode(),
            partner_id="PARTNER-001",
        )

    result = exc_info.value.result

    assert result["status"] == "FAILED"
    assert result["total_events"] == 3
    assert result["successful_events"] == 0
    assert result["failed_events"] == 3


# ==========================================
# TEST 4: RETRY ORIGINAL BATCH
# ==========================================

def test_batch_retry_does_not_duplicate_successful_events(
    monkeypatch
):

    stored_events = {}
    calls = {}
    event_two_failed_once = False

    def mock_consume(**kwargs):

        nonlocal event_two_failed_once

        event = json.loads(kwargs["raw_payload"])
        event_id = event["eventID"]

        calls[event_id] = calls.get(event_id, 0) + 1

        if event_id == "EVENT-002" and not event_two_failed_once:
            event_two_failed_once = True
            raise ValueError("Temporary failure")

        key = (
            kwargs["partner_id"],
            event_id,
            kwargs["event_version"],
        )

        if key in stored_events:
            return {"status": "DUPLICATE"}

        stored_events[key] = event

        return {"status": "CREATED"}

    patch_consumer(monkeypatch, mock_consume)

    raw_payload = json.dumps(make_payload()).encode()

    # First attempt: EVENT-002 fails
    with pytest.raises(
        batch_consumer.EPCISBatchProcessingError
    ) as first_attempt:

        batch_consumer.consume_epcis_batch(
            raw_payload,
            partner_id="PARTNER-001",
        )

    assert first_attempt.value.result["status"] == "PARTIAL_SUCCESS"
    assert len(stored_events) == 2

    # Second attempt: retry the original batch
    second_attempt = batch_consumer.consume_epcis_batch(
        raw_payload,
        partner_id="PARTNER-001",
    )

    assert second_attempt["status"] == "SUCCESS"
    assert second_attempt["successful_events"] == 3

    # EVENT-001 and EVENT-003 were processed twice,
    # but stored only once each.
    assert calls["EVENT-001"] == 2
    assert calls["EVENT-003"] == 2
    assert calls["EVENT-002"] == 2

    assert len(stored_events) == 3
