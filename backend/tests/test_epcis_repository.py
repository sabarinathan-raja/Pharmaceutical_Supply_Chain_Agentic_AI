
from datetime import datetime, timezone

import pytest

from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base
from backend.database import models
from backend.database.models import EPCISEvent, TradingPartner
from backend.repositories.pharma_repository import EPCISEventRepository


# ==========================================
# TEST DATABASE
# ==========================================

@pytest.fixture
def db_session():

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

    db = TestSession()

    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


# ==========================================
# TEST DATA
# ==========================================


def create_test_partner(db, partner_id):

    partner = TradingPartner(
        partner_id=partner_id,
        gln=(
            "0000000000000"
            if partner_id == "PARTNER-001"
            else "0000000000001"
        ),
        partner_name=f"Test Partner {partner_id}",
        role="MANUFACTURER",
        qualification_status="PENDING",
    )

    db.add(partner)
    db.flush()

    return partner



def event_data(
    event_id="urn:epc:example:event:001",
    partner_id="PARTNER-001",
    event_version="2.0",
    payload_hash="hash-001",
):

    return {
        "event_id": event_id,
        "partner_id": partner_id,
        "event_version": event_version,
        "event_type": "ObjectEvent",
        "event_time": datetime(
            2026, 12, 1, 10, 0, tzinfo=timezone.utc
        ),
        "record_time": datetime(
            2026, 12, 1, 10, 1, tzinfo=timezone.utc
        ),
        "biz_step": "shipping",
        "payload_hash": payload_hash,
        "normalized_data": {
            "eventID": event_id,
            "type": "ObjectEvent",
        },
        "processing_status": "RECEIVED",
    }


# ==========================================
# TEST 1: NEW EVENT INSERTION
# ==========================================

def test_create_new_epcis_event(db_session):

    create_test_partner(db_session, "PARTNER-001")

    event, created = EPCISEventRepository.create(
        db_session,
        event_data(),
    )

    db_session.commit()

    assert created is True
    assert event.event_id == "urn:epc:example:event:001"
    assert event.partner_id == "PARTNER-001"

    saved = db_session.scalar(
        select(EPCISEvent).where(
            EPCISEvent.event_id == event.event_id
        )
    )

    assert saved is not None


# ==========================================
# TEST 2: SAME PAYLOAD DUPLICATE
# ==========================================

def test_duplicate_event_same_payload(db_session):

    create_test_partner(db_session, "PARTNER-001")

    first, created_first = EPCISEventRepository.create(
        db_session,
        event_data(),
    )

    db_session.commit()

    second, created_second = EPCISEventRepository.create(
        db_session,
        event_data(),
    )

    db_session.commit()

    assert created_first is True
    assert created_second is False
    assert first.event_pk == second.event_pk

    count = db_session.scalar(
        select(func.count()).select_from(EPCISEvent)
    )

    assert count == 1


# ==========================================
# TEST 3: SAME ID DIFFERENT PAYLOAD
# ==========================================

def test_same_event_id_different_payload_rejected(db_session):

    create_test_partner(db_session, "PARTNER-001")

    EPCISEventRepository.create(
        db_session,
        event_data(payload_hash="hash-original"),
    )

    db_session.commit()

    with pytest.raises(ValueError, match="different payload hash"):

        EPCISEventRepository.create(
            db_session,
            event_data(payload_hash="hash-modified"),
        )


# ==========================================
# TEST 4: SAME EVENT ID DIFFERENT PARTNERS
# ==========================================

def test_same_event_id_different_partners(db_session):

    create_test_partner(db_session, "PARTNER-001")
    create_test_partner(db_session, "PARTNER-002")

    first, created_first = EPCISEventRepository.create(
        db_session,
        event_data(partner_id="PARTNER-001"),
    )

    second, created_second = EPCISEventRepository.create(
        db_session,
        event_data(partner_id="PARTNER-002"),
    )

    db_session.commit()

    assert created_first is True
    assert created_second is True
    assert first.event_id == second.event_id
    assert first.partner_id != second.partner_id

    count = db_session.scalar(
        select(func.count()).select_from(EPCISEvent)
    )

    assert count == 2


# ==========================================
# TEST 5: SAME EVENT ID DIFFERENT VERSIONS
# ==========================================

def test_same_event_id_different_versions(db_session):

    create_test_partner(db_session, "PARTNER-001")

    first, created_first = EPCISEventRepository.create(
        db_session,
        event_data(event_version="2.0"),
    )

    second, created_second = EPCISEventRepository.create(
        db_session,
        event_data(
            event_version="2.1",
            payload_hash="hash-version-2.1",
        ),
    )

    db_session.commit()

    assert created_first is True
    assert created_second is True
    assert first.event_id == second.event_id
    assert first.event_version == "2.0"
    assert second.event_version == "2.1"

    count = db_session.scalar(
        select(func.count()).select_from(EPCISEvent)
    )

    assert count == 2
