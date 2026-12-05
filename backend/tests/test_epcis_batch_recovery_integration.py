
import json

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base
from backend.database import models
from backend.database.models import TradingPartner, EPCISEvent

from backend.domain.services import epcis_consumer as epcis_consumer_module
from backend.domain.services import epcis_batch_consumer


# ==========================================
# SQLITE DATABASE FIXTURE
# ==========================================

@pytest.fixture
def db_session(monkeypatch):

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestSession = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=test_engine)

    monkeypatch.setattr(
        epcis_consumer_module,
        "SessionLocal",
        TestSession,
    )

    db = TestSession()

    partner = TradingPartner(
        partner_id="PARTNER-BATCH-TEST",
        gln="0000000000001",
        partner_name="Batch Recovery Test Partner",
        role="MANUFACTURER",
        qualification_status="PENDING",
    )

    db.add(partner)
    db.commit()

    yield db

    db.close()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


# ==========================================
# EVENT CREATION
# ==========================================

def create_event(event_id, timestamp):

    return {
        "eventID": event_id,
        "type": "ObjectEvent",
        "eventTime": timestamp,

        # Keep recordTime stable across retries.
        "recordTime": timestamp,

        "eventTimeZoneOffset": "+05:30",
        "action": "OBSERVE",
        "bizStep": "shipping",
        "disposition": "in_transit",
        "epcList": [
            f"urn:epc:id:sgtin:0614141.107346.{event_id[-4:]}"
        ],
        "readPoint": {},
        "bizLocation": {},
    }



# ==========================================
# TEST: REAL DATABASE BATCH RECOVERY
# ==========================================

def test_real_database_batch_recovery(
    db_session,
    monkeypatch,
):

    events = [
        create_event(
            "EVENT-0001",
            "2026-12-01T10:00:00Z",
        ),
        create_event(
            "EVENT-0002",
            "2026-12-01T10:05:00Z",
        ),
        create_event(
            "EVENT-0003",
            "2026-12-01T10:10:00Z",
        ),
    ]

    raw_payload = json.dumps({
        "epcisBody": {
            "eventList": events
        }
    }).encode("utf-8")

    # Get the actual EPCISConsumer instance method.
    original_consume = (
        epcis_batch_consumer.epcis_consumer.consume_and_persist
    )

    failed_once = set()

    # ---------------------------------------
    # Fail EVENT-0002 only on first attempt
    # ---------------------------------------

    def fail_second_event_once(
        raw_payload,
        partner_id=None,
        event_version="2.0",
    ):

        event = json.loads(raw_payload)

        event_id = (
            event.get("eventID")
            or event.get("id")
        )

        if (
            event_id == "EVENT-0002"
            and event_id not in failed_once
        ):
            failed_once.add(event_id)

            raise RuntimeError(
                "Simulated temporary processing failure"
            )

        return original_consume(
            raw_payload=raw_payload,
            partner_id=partner_id,
            event_version=event_version,
        )

    monkeypatch.setattr(
        epcis_batch_consumer.epcis_consumer,
        "consume_and_persist",
        fail_second_event_once,
    )

    # =======================================
    # ATTEMPT 1
    # =======================================

    with pytest.raises(
        epcis_batch_consumer.EPCISBatchProcessingError
    ) as first_attempt:

        epcis_batch_consumer.consume_epcis_batch(
            raw_payload=raw_payload,
            partner_id="PARTNER-BATCH-TEST",
            event_version="2.0",
        )

    assert (
        first_attempt.value.result["status"]
        == "PARTIAL_SUCCESS"
    )

    db_session.expire_all()

    first_attempt_events = (
        db_session.query(EPCISEvent).all()
    )

    first_attempt_ids = {
        event.event_id
        for event in first_attempt_events
    }

    assert first_attempt_ids == {
        "EVENT-0001",
        "EVENT-0003",
    }

    # =======================================
    # ATTEMPT 2: RETRY ORIGINAL BATCH
    # =======================================

    result = epcis_batch_consumer.consume_epcis_batch(
        raw_payload=raw_payload,
        partner_id="PARTNER-BATCH-TEST",
        event_version="2.0",
    )

    assert result["status"] == "SUCCESS"
    assert result["total_events"] == 3
    assert result["successful_events"] == 3
    assert result["failed_events"] == 0

    # =======================================
    # FINAL DATABASE VERIFICATION
    # =======================================

    db_session.expire_all()

    final_events = (
        db_session.query(EPCISEvent).all()
    )

    final_event_ids = [
        event.event_id
        for event in final_events
    ]

    assert len(final_events) == 3

    assert set(final_event_ids) == {
        "EVENT-0001",
        "EVENT-0002",
        "EVENT-0003",
    }

    assert len(final_event_ids) == len(
        set(final_event_ids)
    )
