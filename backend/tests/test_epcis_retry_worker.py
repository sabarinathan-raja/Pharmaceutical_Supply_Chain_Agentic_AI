
import pytest

from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.pool import StaticPool

from backend.domain.services import epcis_reliability as reliability
from backend.domain.services import epcis_retry_worker as worker


@pytest.fixture
def retry_worker_db(monkeypatch):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    monkeypatch.setattr(reliability, "engine", test_engine)
    monkeypatch.setattr(worker, "engine", test_engine)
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


def create_retry_event(
    retry_worker_db,
    event_id="EVENT-001",
    due=True,
):
    received = reliability.receive_event(
        partner_id="PARTNER-001",
        event_id=event_id,
        event_version="2.0",
        raw_payload=b'{"eventType":"ObjectEvent"}',
        source_metadata={"source": "RETRY_WORKER_TEST"},
    )

    retry_time = (
        datetime.now(timezone.utc) - timedelta(minutes=1)
        if due
        else datetime.now(timezone.utc) + timedelta(minutes=10)
    )

    with retry_worker_db.begin() as connection:
        connection.execute(
            update(reliability.epcis_inbox)
            .where(
                reliability.epcis_inbox.c.idempotency_key
                == received["idempotency_key"]
            )
            .values(
                status="RETRY_PENDING",
                retry_count=1,
                next_retry_at=retry_time,
            )
        )

    return received["idempotency_key"]


# ==================================================
# 1. CLAIM DUE RETRY EVENTS
# ==================================================

def test_claim_pending_retry_events(retry_worker_db):

    due_key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-DUE",
        due=True,
    )

    future_key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-FUTURE",
        due=False,
    )

    claimed = worker.claim_pending_retries(limit=20)

    assert len(claimed) == 1

    claimed_keys = [
        event["idempotency_key"]
        for event in claimed
    ]

    assert due_key in claimed_keys
    assert future_key not in claimed_keys

    assert claimed[0]["fencing_token"] == 1

    record = reliability.get_inbox_event(due_key)

    assert record["status"] == "PROCESSING"
    assert record["processing_started_at"] is not None
    assert record["lease_expires_at"] is not None
    assert record["fencing_token"] == 1


# ==================================================
# 2. NO DUE EVENTS
# ==================================================

def test_claim_returns_empty_when_no_events_are_due(
    retry_worker_db,
):

    create_retry_event(
        retry_worker_db,
        event_id="EVENT-FUTURE",
        due=False,
    )

    claimed = worker.claim_pending_retries(limit=20)

    assert claimed == []


def test_stale_received_event_is_claimed_for_recovery(retry_worker_db):
    received = reliability.receive_event(
        partner_id="PARTNER-001",
        event_id="EVENT-STALE-RECEIVED",
        event_version="2.0",
        raw_payload=b'{"type":"ObjectEvent"}',
        source_metadata={"source": "STALE_RECEIVED_TEST"},
    )

    stale_time = datetime.now(timezone.utc) - timedelta(minutes=2)
    with retry_worker_db.begin() as connection:
        connection.execute(
            update(reliability.epcis_inbox)
            .where(
                reliability.epcis_inbox.c.idempotency_key
                == received["idempotency_key"]
            )
            .values(received_at=stale_time)
        )

    claimed = worker.claim_pending_retries(limit=20)
    assert len(claimed) == 1
    assert claimed[0]["idempotency_key"] == received["idempotency_key"]
    record = reliability.get_inbox_event(received["idempotency_key"])
    assert record["status"] == "PROCESSING"
    assert record["fencing_token"] == 1


# ==================================================
# 3. SUCCESSFUL CLAIMED EVENT PROCESSING
# ==================================================

def test_process_claimed_event_success(
    retry_worker_db,
    monkeypatch,
):

    key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-SUCCESS",
        due=True,
    )

    captured = {}

    def fake_process_inbox_event(
        idempotency_key,
        fencing_token=None,
    ):
        captured["key"] = idempotency_key
        captured["fencing_token"] = fencing_token

        return {"status": "COMPLETED"}

    monkeypatch.setattr(
        worker,
        "process_inbox_event",
        fake_process_inbox_event,
    )

    result = worker.process_claimed_event(
        key,
        fencing_token=1,
    )

    assert captured["key"] == key
    assert captured["fencing_token"] == 1

    assert result["idempotency_key"] == key
    assert result["fencing_token"] == 1
    assert result["result"]["status"] == "COMPLETED"


# ==================================================
# 4. FAILED CLAIMED EVENT PROCESSING
# ==================================================

def test_process_claimed_event_handles_failure(
    retry_worker_db,
    monkeypatch,
):

    key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-FAILURE",
        due=True,
    )

    def failing_process_inbox_event(
        idempotency_key,
        fencing_token=None,
    ):
        raise RuntimeError("Temporary pipeline failure")

    monkeypatch.setattr(
        worker,
        "process_inbox_event",
        failing_process_inbox_event,
    )

    result = worker.process_claimed_event(
        key,
        fencing_token=1,
    )

    assert result["idempotency_key"] == key
    assert result["fencing_token"] == 1
    assert result["status"] == "ERROR"
    assert result["error"] == "Temporary pipeline failure"


# ==================================================
# 5. COMPLETE RETRY WORKER CYCLE
# ==================================================

def test_process_pending_retries(
    retry_worker_db,
    monkeypatch,
):

    first_key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-101",
        due=True,
    )

    second_key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-102",
        due=True,
    )

    processed_events = []

    def fake_process_inbox_event(
        idempotency_key,
        fencing_token=None,
    ):
        processed_events.append({
            "idempotency_key": idempotency_key,
            "fencing_token": fencing_token,
        })

        return {"status": "COMPLETED"}

    monkeypatch.setattr(
        worker,
        "process_inbox_event",
        fake_process_inbox_event,
    )

    result = worker.process_pending_retries(limit=20)

    assert result["status"] == "COMPLETED"
    assert result["claimed_count"] == 2

    processed_keys = {
        event["idempotency_key"]
        for event in processed_events
    }

    assert processed_keys == {
        first_key,
        second_key,
    }

    assert len(result["results"]) == 2

    # Every processed event must receive a fencing token.
    assert all(
        event["fencing_token"] >= 1
        for event in processed_events
    )


# ==================================================
# 6. INVALID WORKER LIMIT
# ==================================================

@pytest.mark.parametrize("limit", [0, -1, 101])
def test_claim_rejects_invalid_limit(
    retry_worker_db,
    limit,
):

    with pytest.raises(
        ValueError,
        match="limit must be between 1 and 100",
    ):
        worker.claim_pending_retries(limit=limit)


# ==================================================
# 7. EXPIRED PROCESSING LEASE RECOVERY
# ==================================================

def test_expired_processing_lease_can_be_reclaimed(
    retry_worker_db,
):

    key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-EXPIRED-LEASE",
        due=True,
    )

    expired_time = (
        datetime.now(timezone.utc) - timedelta(minutes=10)
    )

    with retry_worker_db.begin() as connection:

        connection.execute(
            update(reliability.epcis_inbox)
            .where(
                reliability.epcis_inbox.c.idempotency_key == key
            )
            .values(
                status="PROCESSING",
                processing_started_at=expired_time,
                lease_expires_at=expired_time,
                next_retry_at=None,
                fencing_token=5,
            )
        )

    claimed = worker.claim_pending_retries(limit=20)

    # Verify that the expired event was reclaimed.
    assert any(
        event["idempotency_key"] == key
        for event in claimed
    )

    claimed_event = next(
        event
        for event in claimed
        if event["idempotency_key"] == key
    )

    # Token must increase after reclaim.
    assert claimed_event["fencing_token"] == 6

    record = reliability.get_inbox_event(key)

    assert record["status"] == "PROCESSING"
    assert record["fencing_token"] == 6

    actual_lease = record["lease_expires_at"]

    if actual_lease.tzinfo is None:
        actual_lease = actual_lease.replace(
            tzinfo=timezone.utc
        )

    assert actual_lease > expired_time


# ==================================================
# 8. FENCING TOKEN INCREMENTS ON RECLAIM
# ==================================================

def test_fencing_token_increments_on_each_claim(
    retry_worker_db,
):

    key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-TOKEN-INCREMENT",
        due=True,
    )

    first_claim = worker.claim_pending_retries(limit=20)

    assert first_claim[0]["idempotency_key"] == key
    assert first_claim[0]["fencing_token"] == 1

    # Simulate expiry of the first worker's lease.
    expired_time = (
        datetime.now(timezone.utc) - timedelta(minutes=10)
    )

    with retry_worker_db.begin() as connection:
        connection.execute(
            update(reliability.epcis_inbox)
            .where(
                reliability.epcis_inbox.c.idempotency_key == key
            )
            .values(
                lease_expires_at=expired_time,
            )
        )

    second_claim = worker.claim_pending_retries(limit=20)

    assert second_claim[0]["idempotency_key"] == key
    assert second_claim[0]["fencing_token"] == 2

    record = reliability.get_inbox_event(key)

    assert record["fencing_token"] == 2
    assert record["status"] == "PROCESSING"


# ==================================================
# 9. STALE WORKER MUST BE REJECTED
# ==================================================

def test_stale_worker_cannot_process_reclaimed_event(
    retry_worker_db,
):
    key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-STALE-WORKER",
        due=True,
    )

    # Worker A claims the event.
    first_claim = worker.claim_pending_retries(limit=20)

    assert first_claim[0]["fencing_token"] == 1

    # Simulate Worker A lease expiry.
    expired_time = (
        datetime.now(timezone.utc) - timedelta(minutes=10)
    )

    with retry_worker_db.begin() as connection:
        connection.execute(
            update(reliability.epcis_inbox)
            .where(
                reliability.epcis_inbox.c.idempotency_key == key
            )
            .values(
                lease_expires_at=expired_time,
            )
        )

    # Worker B reclaims the event.
    second_claim = worker.claim_pending_retries(limit=20)

    assert second_claim[0]["fencing_token"] == 2

    processor_called = False

    def fake_processor(
        raw_payload,
        partner_id=None,
        event_version=None,
    ):
        nonlocal processor_called
        processor_called = True

    # Worker A tries processing with old token 1.
    result = reliability.process_event(
        idempotency_key=key,
        processor=fake_processor,
        max_retries=3,
        fencing_token=1,
    )

    assert result["status"] == "STALE_WORKER"
    assert processor_called is False

    # Worker B must retain ownership.
    record = reliability.get_inbox_event(key)

    assert record["status"] == "PROCESSING"
    assert record["fencing_token"] == 2


# ==================================================
# 10. CURRENT WORKER CAN PROCESS EVENT
# ==================================================

def test_current_worker_can_process_reclaimed_event(
    retry_worker_db,
):
    key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-CURRENT-WORKER",
        due=True,
    )

    # Worker A claims token 1.
    worker.claim_pending_retries(limit=20)

    expired_time = (
        datetime.now(timezone.utc) - timedelta(minutes=10)
    )

    with retry_worker_db.begin() as connection:
        connection.execute(
            update(reliability.epcis_inbox)
            .where(
                reliability.epcis_inbox.c.idempotency_key == key
            )
            .values(
                lease_expires_at=expired_time,
            )
        )

    # Worker B reclaims token 2.
    second_claim = worker.claim_pending_retries(limit=20)

    current_token = second_claim[0]["fencing_token"]

    assert current_token == 2

    processor_calls = []

    def fake_processor(
        raw_payload,
        partner_id=None,
        event_version=None,
    ):
        processor_calls.append({
            "partner_id": partner_id,
            "event_version": event_version,
        })

    result = reliability.process_event(
        idempotency_key=key,
        processor=fake_processor,
        max_retries=3,
        fencing_token=current_token,
    )

    assert result["status"] == "COMPLETED"
    assert len(processor_calls) == 1

    record = reliability.get_inbox_event(key)

    assert record["status"] == "COMPLETED"
    assert record["fencing_token"] == 2

# ==================================================
# 11. SAME EVENT CANNOT BE CLAIMED TWICE
# ==================================================

def test_same_event_cannot_be_claimed_twice(
    retry_worker_db,
):
    key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-DUPLICATE-CLAIM",
        due=True,
    )

    # Worker A claims the event.
    worker_a_claim = worker.claim_pending_retries(limit=20)

    assert len(worker_a_claim) == 1
    assert worker_a_claim[0]["idempotency_key"] == key
    assert worker_a_claim[0]["fencing_token"] == 1

    # Worker B tries to claim the same event.
    worker_b_claim = worker.claim_pending_retries(limit=20)

    # Active lease prevents another claim.
    assert worker_b_claim == []

    record = reliability.get_inbox_event(key)

    assert record["status"] == "PROCESSING"
    assert record["fencing_token"] == 1


# ==================================================
# 12. MULTIPLE WORKERS CLAIM DIFFERENT EVENTS
# ==================================================

def test_multiple_workers_claim_different_events(
    retry_worker_db,
):
    first_key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-WORKER-A",
        due=True,
    )

    second_key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-WORKER-B",
        due=True,
    )

    # Simulate Worker A claiming one event.
    worker_a_claim = worker.claim_pending_retries(limit=1)

    assert len(worker_a_claim) == 1

    # Simulate Worker B claiming the next available event.
    worker_b_claim = worker.claim_pending_retries(limit=1)

    assert len(worker_b_claim) == 1

    worker_a_key = worker_a_claim[0]["idempotency_key"]
    worker_b_key = worker_b_claim[0]["idempotency_key"]

    # Workers must not receive the same event.
    assert worker_a_key != worker_b_key

    assert {
        worker_a_key,
        worker_b_key,
    } == {
        first_key,
        second_key,
    }

    assert worker_a_claim[0]["fencing_token"] == 1
    assert worker_b_claim[0]["fencing_token"] == 1

    # No more eligible events.
    assert worker.claim_pending_retries(limit=1) == []


# ==================================================
# 13. RETRY WORKER METRICS
# ==================================================

def test_retry_worker_stats_counts_event_statuses(
    retry_worker_db,
):
    completed_key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-METRIC-COMPLETED",
        due=True,
    )

    pending_key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-METRIC-PENDING",
        due=True,
    )

    # Mark one event as completed.
    with retry_worker_db.begin() as connection:
        connection.execute(
            update(reliability.epcis_inbox)
            .where(
                reliability.epcis_inbox.c.idempotency_key
                == completed_key
            )
            .values(status="COMPLETED")
        )

    stats = worker.get_retry_worker_stats()

    assert stats["total_events"] == 2
    assert stats["completed"] == 1
    assert stats["retry_pending"] == 1
    assert stats["processing"] == 0
    assert stats["expired_leases"] == 0


# ==================================================
# 14. EXPIRED LEASE METRIC
# ==================================================

def test_retry_worker_stats_detects_expired_lease(
    retry_worker_db,
):
    key = create_retry_event(
        retry_worker_db,
        event_id="EVENT-METRIC-EXPIRED",
        due=True,
    )

    expired_time = (
        datetime.now(timezone.utc) - timedelta(minutes=10)
    )

    with retry_worker_db.begin() as connection:
        connection.execute(
            update(reliability.epcis_inbox)
            .where(
                reliability.epcis_inbox.c.idempotency_key == key
            )
            .values(
                status="PROCESSING",
                lease_expires_at=expired_time,
            )
        )

    stats = worker.get_retry_worker_stats()

    assert stats["processing"] == 1
    assert stats["expired_leases"] == 1
