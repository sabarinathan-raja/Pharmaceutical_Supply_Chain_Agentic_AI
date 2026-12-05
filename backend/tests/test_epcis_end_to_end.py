
import pytest

from sqlalchemy import create_engine
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.pool import StaticPool

from backend.domain.services import epcis_reliability as reliability
from backend.domain.services import epcis_pipeline as pipeline


@pytest.fixture
def reliability_db(monkeypatch):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # Both modules must use the same isolated test database.
    monkeypatch.setattr(reliability, "engine", test_engine)
    monkeypatch.setattr(pipeline, "engine", test_engine)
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


def receive_test_event():
    return reliability.receive_event(
        partner_id="PARTNER-001",
        event_id="EVENT-E2E-001",
        event_version="2.0",
        raw_payload=b'{"eventType":"ObjectEvent"}',
        source_metadata={"source": "E2E_TEST"},
    )


# ==========================================
# 1. INBOX PIPELINE SUCCESS
# ==========================================

def test_process_inbox_event_success(
    reliability_db,
    monkeypatch,
):
    received = receive_test_event()
    captured = {}

    def fake_processor(
        raw_payload,
        partner_id=None,
        event_version=None,
    ):
        captured["payload"] = raw_payload
        captured["partner_id"] = partner_id
        captured["event_version"] = event_version
        return {"status": "SUCCESS"}

    monkeypatch.setattr(
        pipeline,
        "build_epcis_processor",
        lambda: fake_processor,
    )

    result = pipeline.process_inbox_event(
        received["idempotency_key"]
    )

    assert result["status"] == "COMPLETED"
    assert captured["payload"] == b'{"eventType":"ObjectEvent"}'
    assert captured["partner_id"] == "PARTNER-001"
    assert captured["event_version"] == "2.0"

    record = reliability.get_inbox_event(
        received["idempotency_key"]
    )
    assert record["status"] == "COMPLETED"


# ==========================================
# 2. MISSING INBOX EVENT
# ==========================================

def test_process_inbox_event_not_found(reliability_db):

    with pytest.raises(
        ValueError,
        match="EPCIS inbox event not found",
    ):
        pipeline.process_inbox_event(
            "UNKNOWN-IDEMPOTENCY-KEY"
        )


# ==========================================
# 3. DLQ PIPELINE REPLAY SUCCESS
# ==========================================

def test_process_dlq_event_success(
    reliability_db,
    monkeypatch,
):
    received = receive_test_event()

    reliability.move_to_dlq(
        idempotency_key=received["idempotency_key"],
        failure_reason="Initial processing failure",
        retry_count=3,
    )

    dlq_id = reliability.get_dlq_events()[0]["dlq_id"]
    captured = {}

    def fake_processor(
        raw_payload,
        partner_id=None,
        event_version=None,
    ):
        captured["payload"] = raw_payload
        captured["partner_id"] = partner_id
        captured["event_version"] = event_version
        return {"status": "SUCCESS"}

    monkeypatch.setattr(
        pipeline,
        "build_epcis_processor",
        lambda: fake_processor,
    )

    result = pipeline.process_dlq_event(dlq_id)

    assert result["status"] == "REPLAYED"
    assert captured["partner_id"] == "PARTNER-001"
    assert captured["event_version"] == "2.0"

    inbox_record = reliability.get_inbox_event(
        received["idempotency_key"]
    )
    assert inbox_record["status"] == "COMPLETED"

    dlq_record = reliability.get_dlq_events()[0]
    assert dlq_record["status"] == "REPLAYED"


# ==========================================
# 4. MISSING DLQ EVENT
# ==========================================

def test_process_dlq_event_not_found(reliability_db):

    with pytest.raises(
        ValueError,
        match="DLQ event not found",
    ):
        pipeline.process_dlq_event(
            "UNKNOWN-DLQ-ID"
        )


# ==========================================
# 5. INBOX PROCESSOR FAILURE
# ==========================================

def test_process_inbox_event_failure_schedules_retry(
    reliability_db,
    monkeypatch,
):
    received = receive_test_event()

    def failing_processor(
        raw_payload,
        partner_id=None,
        event_version=None,
    ):
        raise RuntimeError("Simulated pipeline failure")

    monkeypatch.setattr(
        pipeline,
        "build_epcis_processor",
        lambda: failing_processor,
    )

    result = pipeline.process_inbox_event(
        received["idempotency_key"]
    )

    assert result["status"] == "RETRY_PENDING"
    assert result["retry_count"] == 1

    record = reliability.get_inbox_event(
        received["idempotency_key"]
    )
    assert record["status"] == "RETRY_PENDING"
    assert record["retry_count"] == 1
