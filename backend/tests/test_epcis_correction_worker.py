import hashlib
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, insert, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.domain.services import (
    epcis_reliability as reliability,
    epcis_correction_service as correction_service,
    epcis_correction_worker as worker,
)
from backend.database.models import EPCISEvent
from backend.repositories.pharma_repository import EPCISEventRepository
from backend.domain.exceptions import EPCISPayloadConflictError


@pytest.fixture
def correction_worker_db(monkeypatch):
    """
    Isolated SQLite database.
    Production PostgreSQL database is never used.
    """
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    monkeypatch.setattr(reliability, "engine", test_engine)
    monkeypatch.setattr(worker, "engine", test_engine)
    monkeypatch.setattr(correction_service, "engine", test_engine)

    reliability.initialize_reliability_tables()
    correction_service.initialize_correction_table()

    yield test_engine

    test_engine.dispose()


@pytest.fixture
def correction_records(correction_worker_db):
    now = datetime.now(timezone.utc)

    dlq_id = "test-dlq-001"
    correction_id = "test-correction-001"
    idempotency_key = "test-idempotency-key-001"

    original_payload = b'{"event":"original"}'
    corrected_payload = b'{"event":"corrected"}'

    payload_hash = hashlib.sha256(
        corrected_payload
    ).hexdigest()

    with correction_worker_db.begin() as connection:
        connection.execute(
            insert(reliability.epcis_inbox).values(
                id="test-inbox-001",
                idempotency_key=idempotency_key,
                partner_id="TEST_PARTNER",
                event_id="urn:uuid:test-event-001",
                event_version="2.0",
                payload_hash=hashlib.sha256(
                    original_payload
                ).hexdigest(),
                raw_payload=original_payload,
                source_metadata="{}",
                status="QUARANTINED",
                retry_count=0,
                last_error="Original validation failure",
                received_at=now,
                updated_at=now,
                next_retry_at=None,
                processing_started_at=None,
                lease_expires_at=None,
                fencing_token=0,
            )
        )

        connection.execute(
            insert(reliability.epcis_dlq).values(
                dlq_id=dlq_id,
                idempotency_key=idempotency_key,
                partner_id="TEST_PARTNER",
                event_id="urn:uuid:test-event-001",
                event_version="2.0",
                payload_hash=hashlib.sha256(
                    original_payload
                ).hexdigest(),
                raw_payload=original_payload,
                source_metadata="{}",
                failure_reason="Original validation failure",
                retry_count=0,
                status="QUARANTINED",
                created_at=now,
                replayed_at=None,
                processing_started_at=None,
                lease_expires_at=None,
                next_retry_at=None,
            )
        )

        connection.execute(
            insert(correction_service.epcis_corrections).values(
                correction_id=correction_id,
                original_dlq_id=dlq_id,
                partner_id="TEST_PARTNER",
                original_event_id="urn:uuid:test-event-001",
                corrected_payload_hash=payload_hash,
                corrected_payload=corrected_payload,
                correction_reason="Test correction",
                status="VALIDATED",
                created_at=now,
                processing_started_at=None,
            )
        )

    return {
        "dlq_id": dlq_id,
        "correction_id": correction_id,
        "idempotency_key": idempotency_key,
    }


def read_record(engine, table, condition):
    with engine.connect() as connection:
        row = connection.execute(
            select(table).where(condition)
        ).mappings().one_or_none()

    return dict(row) if row else None


@pytest.fixture
def mock_audit(monkeypatch):
    audit_calls = []

    def fake_audit(**kwargs):
        audit_calls.append(kwargs)
        return kwargs

    monkeypatch.setattr(
        worker,
        "record_correction_audit",
        fake_audit,
    )

    return audit_calls


# ==========================================================
# 1. SUCCESSFUL CORRECTION REPLAY
# ==========================================================

def test_successful_correction_replay(
    correction_worker_db,
    correction_records,
    monkeypatch,
    mock_audit,
):
    processor_calls = []

    # FIX: Match the worker's raw_payload keyword argument.
    def fake_processor(raw_payload, partner_id, event_version="2.0", correction_context=None):
        processor_calls.append((raw_payload, partner_id, event_version, correction_context))
        return {"status": "SUCCESS"}

    monkeypatch.setattr(
        worker,
        "process_epcis_payload",
        fake_processor,
    )

    result = worker.replay_corrected_payload(
        correction_records["correction_id"]
    )

    assert result["status"] == "COMPLETED"
    assert len(processor_calls) == 1
    assert processor_calls[0][2] == "2.0"
    assert processor_calls[0][3]["correction_id"] == correction_records["correction_id"]

    correction = read_record(
        correction_worker_db,
        correction_service.epcis_corrections,
        correction_service.epcis_corrections.c.correction_id
        == correction_records["correction_id"],
    )

    dlq = read_record(
        correction_worker_db,
        reliability.epcis_dlq,
        reliability.epcis_dlq.c.dlq_id
        == correction_records["dlq_id"],
    )

    inbox = read_record(
        correction_worker_db,
        reliability.epcis_inbox,
        reliability.epcis_inbox.c.idempotency_key
        == correction_records["idempotency_key"],
    )

    assert correction["status"] == "COMPLETED"

    assert dlq["status"] == "CORRECTED_REPLAYED"
    assert dlq["replayed_at"] is not None

    assert inbox["status"] == "COMPLETED"
    assert inbox["last_error"] is None
    assert inbox["next_retry_at"] is None
    assert inbox["processing_started_at"] is None
    assert inbox["lease_expires_at"] is None

    assert any(
        item["action"] == "REPLAY_COMPLETED"
        for item in mock_audit
    )


# ==========================================================
# 2. PROCESSING FAILURE
# ==========================================================

def test_correction_replay_failure_returns_to_retry_pending(
    correction_worker_db,
    correction_records,
    monkeypatch,
    mock_audit,
):
    # FIX: Match the worker's raw_payload keyword argument.
    def failing_processor(raw_payload, partner_id, event_version="2.0", correction_context=None):
        raise RuntimeError("Simulated EPCIS processing failure")

    monkeypatch.setattr(
        worker,
        "process_epcis_payload",
        failing_processor,
    )

    with pytest.raises(RuntimeError):
        worker.replay_corrected_payload(
            correction_records["correction_id"]
        )

    correction = read_record(
        correction_worker_db,
        correction_service.epcis_corrections,
        correction_service.epcis_corrections.c.correction_id
        == correction_records["correction_id"],
    )

    dlq = read_record(
        correction_worker_db,
        reliability.epcis_dlq,
        reliability.epcis_dlq.c.dlq_id
        == correction_records["dlq_id"],
    )

    inbox = read_record(
        correction_worker_db,
        reliability.epcis_inbox,
        reliability.epcis_inbox.c.idempotency_key
        == correction_records["idempotency_key"],
    )

    assert correction["status"] == "RETRY_PENDING"
    assert dlq["status"] == "QUARANTINED"
    assert inbox["status"] == "QUARANTINED"

    assert any(
        item["action"] == "REPLAY_FAILED"
        for item in mock_audit
    )


# ==========================================================
# 3. MISSING DLQ RECORD
# ==========================================================

def test_missing_dlq_does_not_complete_correction(
    correction_worker_db,
    correction_records,
    monkeypatch,
    mock_audit,
):
    # FIX: Match the worker's raw_payload keyword argument.
    def fake_processor(raw_payload, partner_id, event_version="2.0", correction_context=None):
        return {"status": "COMPLETED"}

    monkeypatch.setattr(
        worker,
        "process_epcis_payload",
        fake_processor,
    )

    # Remove the original DLQ record before replay.
    with correction_worker_db.begin() as connection:
        connection.execute(
            reliability.epcis_dlq.delete().where(
                reliability.epcis_dlq.c.dlq_id
                == correction_records["dlq_id"]
            )
        )

    with pytest.raises(Exception):
        worker.replay_corrected_payload(
            correction_records["correction_id"]
        )

    correction = read_record(
        correction_worker_db,
        correction_service.epcis_corrections,
        correction_service.epcis_corrections.c.correction_id
        == correction_records["correction_id"],
    )

    inbox = read_record(
        correction_worker_db,
        reliability.epcis_inbox,
        reliability.epcis_inbox.c.idempotency_key
        == correction_records["idempotency_key"],
    )

    assert correction["status"] == "RETRY_PENDING"
    assert inbox["status"] == "QUARANTINED"


# ==========================================================
# 4. DUPLICATE REPLAY MUST NOT PROCESS AGAIN
# ==========================================================

def test_completed_correction_is_not_replayed_again(
    correction_worker_db,
    correction_records,
    monkeypatch,
    mock_audit,
):
    processor_calls = []

    # FIX: Match the worker's raw_payload keyword argument.
    def fake_processor(raw_payload, partner_id, event_version="2.0", correction_context=None):
        processor_calls.append(raw_payload)
        return {"status": "COMPLETED"}

    monkeypatch.setattr(
        worker,
        "process_epcis_payload",
        fake_processor,
    )

    # First replay.
    first_result = worker.replay_corrected_payload(
        correction_records["correction_id"]
    )

    assert first_result["status"] == "COMPLETED"
    assert len(processor_calls) == 1

    # Second replay must not call the processor again.
    second_result = worker.replay_corrected_payload(
        correction_records["correction_id"]
    )

    assert second_result["status"] == "ALREADY_COMPLETED"
    assert len(processor_calls) == 1


def test_replay_start_audit_failure_releases_claim(
    correction_worker_db,
    correction_records,
    monkeypatch,
):
    processor_calls = []

    def fake_processor(raw_payload, partner_id, event_version="2.0", correction_context=None):
        processor_calls.append(raw_payload)
        return {"status": "SUCCESS"}

    audit_actions = []

    def failing_start_audit(**kwargs):
        audit_actions.append(kwargs["action"])
        if kwargs["action"] == "REPLAY_STARTED":
            raise RuntimeError("Audit database unavailable")

    monkeypatch.setattr(worker, "process_epcis_payload", fake_processor)
    monkeypatch.setattr(worker, "record_correction_audit", failing_start_audit)

    with pytest.raises(RuntimeError, match="Audit database unavailable"):
        worker.replay_corrected_payload(correction_records["correction_id"])

    correction = read_record(
        correction_worker_db,
        correction_service.epcis_corrections,
        correction_service.epcis_corrections.c.correction_id
        == correction_records["correction_id"],
    )
    assert correction["status"] == "RETRY_PENDING"
    assert processor_calls == []
    assert "REPLAY_FAILED" in audit_actions


def test_completion_audit_failure_does_not_reverse_success(
    correction_worker_db,
    correction_records,
    monkeypatch,
):
    def fake_processor(raw_payload, partner_id, event_version="2.0", correction_context=None):
        return {"status": "SUCCESS"}

    def failing_completion_audit(**kwargs):
        if kwargs["action"] == "REPLAY_COMPLETED":
            raise RuntimeError("Audit database unavailable")
        return kwargs

    monkeypatch.setattr(worker, "process_epcis_payload", fake_processor)
    monkeypatch.setattr(
        worker,
        "record_correction_audit",
        failing_completion_audit,
    )

    result = worker.replay_corrected_payload(correction_records["correction_id"])

    assert result["status"] == "COMPLETED"
    assert "audit_warning" in result

    correction = read_record(
        correction_worker_db,
        correction_service.epcis_corrections,
        correction_service.epcis_corrections.c.correction_id
        == correction_records["correction_id"],
    )
    dlq = read_record(
        correction_worker_db,
        reliability.epcis_dlq,
        reliability.epcis_dlq.c.dlq_id
        == correction_records["dlq_id"],
    )
    inbox = read_record(
        correction_worker_db,
        reliability.epcis_inbox,
        reliability.epcis_inbox.c.idempotency_key
        == correction_records["idempotency_key"],
    )

    assert correction["status"] == "COMPLETED"
    assert dlq["status"] == "CORRECTED_REPLAYED"
    assert inbox["status"] == "COMPLETED"



def test_normal_repository_create_still_rejects_changed_hash():
    test_engine = create_engine("sqlite://")
    EPCISEvent.__table__.create(test_engine)

    data = {
        "event_id": "urn:uuid:normal-conflict-test",
        "event_type": "ObjectEvent",
        "event_time": datetime.now(timezone.utc),
        "biz_step": "shipping",
        "payload_hash": "original-hash",
        "partner_id": None,
        "event_version": "2.0",
        "normalized_data": {"biz_step": "shipping"},
    }

    try:
        with Session(test_engine) as db:
            EPCISEventRepository.create(db, data)
            db.commit()

            changed = dict(data)
            changed["payload_hash"] = "changed-hash"
            changed["biz_step"] = "receiving"
            changed["normalized_data"] = {"biz_step": "receiving"}

            with pytest.raises(EPCISPayloadConflictError):
                EPCISEventRepository.create(db, changed)
    finally:
        test_engine.dispose()


def test_authorized_repository_correction_updates_existing_event():
    test_engine = create_engine("sqlite://")
    EPCISEvent.__table__.create(test_engine)

    data = {
        "event_id": "urn:uuid:authorized-correction-test",
        "event_type": "ObjectEvent",
        "event_time": datetime.now(timezone.utc),
        "biz_step": "shipping",
        "payload_hash": "original-hash",
        "partner_id": None,
        "event_version": "2.0",
        "normalized_data": {"biz_step": "shipping"},
    }
    context = {
        "correction_id": "correction-test",
        "original_dlq_id": "dlq-test",
        "event_id": data["event_id"],
        "resolved_partner_id": None,
        "event_version": "2.0",
        "normalized_event_hash": "corrected-hash",
    }

    try:
        with Session(test_engine) as db:
            original, created = EPCISEventRepository.create(db, data)
            assert created is True
            db.commit()

            corrected = dict(data)
            corrected.update({
                "biz_step": "receiving",
                "payload_hash": "corrected-hash",
                "normalized_data": {"biz_step": "receiving"},
            })

            stored, was_created = EPCISEventRepository.apply_correction(
                db, corrected, context
            )
            db.commit()

            assert was_created is False
            assert stored.event_pk == original.event_pk
            assert stored.biz_step == "receiving"
            assert stored.payload_hash == "corrected-hash"
            assert stored.processing_status == "CORRECTED_NORMALIZED"
    finally:
        test_engine.dispose()
