
import pytest

from sqlalchemy import create_engine
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.pool import StaticPool

from backend.domain.services import epcis_reliability as reliability


@pytest.fixture
def reliability_db(monkeypatch):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    monkeypatch.setattr(reliability, "engine", test_engine)
    monkeypatch.setattr(reliability, "insert", sqlite_insert)

    reliability.initialize_reliability_tables()

    yield test_engine

    reliability.metadata.drop_all(
        bind=test_engine,
        tables=[
            reliability.epcis_inbox,
            reliability.epcis_dlq,
        ],
    )
    test_engine.dispose()


def receive_test_event(
    partner_id="PARTNER-001",
    event_id="EVENT-001",
    event_version="2.0",
    raw_payload=b'{"eventType":"ObjectEvent"}',
):
    return reliability.receive_event(
        partner_id=partner_id,
        event_id=event_id,
        event_version=event_version,
        raw_payload=raw_payload,
        source_metadata={"source": "AUTOMATED_TEST"},
    )


# 1. NEW EVENT INSERTION
def test_receive_new_event(reliability_db):
    result = receive_test_event()

    assert result["status"] == "ACCEPTED"

    record = reliability.get_inbox_event(result["idempotency_key"])

    assert record is not None
    assert record["status"] == "RECEIVED"
    assert record["retry_count"] == 0


# 2. DUPLICATE EVENT DETECTION
def test_duplicate_event_detection(reliability_db):
    first = receive_test_event()
    second = receive_test_event()

    assert first["status"] == "ACCEPTED"
    assert second["status"] == "DUPLICATE"
    assert first["idempotency_key"] == second["idempotency_key"]


# 3. PAYLOAD CONFLICT QUARANTINE
def test_conflicting_payload_quarantine(reliability_db):
    first = receive_test_event()

    second = receive_test_event(
        raw_payload=b'{"eventType":"AggregationEvent"}'
    )

    assert first["status"] == "ACCEPTED"
    assert second["status"] == "QUARANTINED"

    record = reliability.get_inbox_event(first["idempotency_key"])

    assert record["status"] == "QUARANTINED"

    dlq_records = reliability.get_dlq_events()

    assert len(dlq_records) == 1
    assert dlq_records[0]["status"] == "QUARANTINED"


# 4. PARTNER-SCOPED IDEMPOTENCY
def test_partner_scoped_event_identity(reliability_db):
    first = receive_test_event(partner_id="PARTNER-001")
    second = receive_test_event(partner_id="PARTNER-002")

    assert first["status"] == "ACCEPTED"
    assert second["status"] == "ACCEPTED"
    assert first["idempotency_key"] != second["idempotency_key"]


# 5. SUCCESSFUL EVENT PROCESSING
def test_process_event_success(reliability_db):
    received = receive_test_event()
    captured = {}

    def processor(raw_payload, partner_id, event_version):
        captured["payload"] = raw_payload
        captured["partner_id"] = partner_id
        captured["event_version"] = event_version
        return {"status": "SUCCESS"}

    result = reliability.process_event(
        received["idempotency_key"],
        processor,
    )

    assert result["status"] == "COMPLETED"
    assert captured["payload"] == b'{"eventType":"ObjectEvent"}'
    assert captured["partner_id"] == "PARTNER-001"
    assert captured["event_version"] == "2.0"

    record = reliability.get_inbox_event(received["idempotency_key"])
    assert record["status"] == "COMPLETED"


# 6. ALREADY COMPLETED EVENT
def test_completed_event_is_not_processed_again(reliability_db):
    received = receive_test_event()
    processor_calls = []

    def processor(raw_payload):
        processor_calls.append(raw_payload)
        return True

    first_result = reliability.process_event(
        received["idempotency_key"],
        processor,
    )

    second_result = reliability.process_event(
        received["idempotency_key"],
        processor,
    )

    assert first_result["status"] == "COMPLETED"
    assert second_result["status"] == "ALREADY_COMPLETED"
    assert len(processor_calls) == 1


# 7. RETRY HANDLING
def test_processing_failure_creates_retry_pending(reliability_db):
    received = receive_test_event()

    def failing_processor(raw_payload):
        raise RuntimeError("Temporary processing failure")

    result = reliability.process_event(
        received["idempotency_key"],
        failing_processor,
        max_retries=3,
    )

    assert result["status"] == "RETRY_PENDING"
    assert result["retry_count"] == 1
    assert result["next_retry_at"] is not None

    record = reliability.get_inbox_event(received["idempotency_key"])

    assert record["status"] == "RETRY_PENDING"
    assert record["retry_count"] == 1
    assert record["next_retry_at"] is not None


# 8. MAX RETRIES MOVE EVENT TO DLQ
def test_max_retries_move_event_to_dlq(reliability_db):
    received = receive_test_event()

    def failing_processor(raw_payload):
        raise RuntimeError("Permanent processing failure")

    result = reliability.process_event(
        received["idempotency_key"],
        failing_processor,
        max_retries=1,
    )

    assert result["status"] == "DLQ"
    assert result["retry_count"] == 1

    record = reliability.get_inbox_event(received["idempotency_key"])
    assert record["status"] == "DLQ"

    dlq_records = reliability.get_dlq_events()

    assert len(dlq_records) == 1
    assert dlq_records[0]["status"] == "PENDING_REPLAY"


# 9. MANUAL MOVE TO DLQ
def test_manual_move_to_dlq(reliability_db):
    received = receive_test_event()

    result = reliability.move_to_dlq(
        idempotency_key=received["idempotency_key"],
        failure_reason="Manual reliability test",
        retry_count=3,
    )

    assert result["status"] == "DLQ"

    record = reliability.get_inbox_event(received["idempotency_key"])

    assert record["status"] == "DLQ"
    assert record["retry_count"] == 3


# 10. SUCCESSFUL DLQ REPLAY
def test_successful_dlq_replay(reliability_db):
    received = receive_test_event()

    reliability.move_to_dlq(
        idempotency_key=received["idempotency_key"],
        failure_reason="Initial processing failure",
        retry_count=3,
    )

    dlq_records = reliability.get_dlq_events()
    assert len(dlq_records) == 1

    dlq_id = dlq_records[0]["dlq_id"]
    captured = {}

    def processor(raw_payload, partner_id, event_version):
        captured["partner_id"] = partner_id
        captured["event_version"] = event_version
        return True

    result = reliability.replay_dlq_event(dlq_id, processor)

    assert result["status"] == "REPLAYED"
    assert captured["partner_id"] == "PARTNER-001"
    assert captured["event_version"] == "2.0"

    record = reliability.get_inbox_event(received["idempotency_key"])
    assert record["status"] == "COMPLETED"

    updated_dlq = reliability.get_dlq_events()
    assert updated_dlq[0]["status"] == "REPLAYED"


# 11. FAILED REPLAY RECOVERY
def test_failed_replay_returns_to_pending(reliability_db):
    received = receive_test_event()

    reliability.move_to_dlq(
        idempotency_key=received["idempotency_key"],
        failure_reason="Initial processing failure",
        retry_count=3,
    )

    dlq_id = reliability.get_dlq_events()[0]["dlq_id"]

    def failing_processor(raw_payload):
        raise RuntimeError("Replay failed")

    with pytest.raises(RuntimeError, match="Replay failed"):
        reliability.replay_dlq_event(dlq_id, failing_processor)

    dlq_record = reliability.get_dlq_events()[0]
    assert dlq_record["status"] == "PENDING_REPLAY"

    inbox_record = reliability.get_inbox_event(
        received["idempotency_key"]
    )

    assert inbox_record["status"] == "RETRY_PENDING"
