
from datetime import date

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base
from backend.database import models

from backend.database.models import (
    Product,
    LotBatch,
    SerializedItem,
)

from backend.agents.identity_agent import identify_product


# ==========================================
# TEST DATABASE
# ==========================================

@pytest.fixture
def db_session():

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

    db = TestSession()

    try:
        yield db

    finally:
        db.close()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


# ==========================================
# TEST DATA
# ==========================================

def create_test_product(db):

    product = Product(
        product_id="TEST-PRODUCT-001",
        gtin="01234567890128",
        product_name="Test Pharmaceutical Product",
        market="India",
        status="ACTIVE",
    )

    db.add(product)
    db.flush()

    lot = LotBatch(
        lot_id="TEST-LOT-001",
        product_id=product.product_id,
        batch_no="BATCH-001",
        expiry_date=date(2027, 12, 31),
        source="TEST",
    )

    db.add(lot)
    db.flush()

    serial = SerializedItem(
        serial_id="TEST-SERIAL-ID-001",
        gtin=product.gtin,
        serial="SERIAL-001",
        lot_id=lot.lot_id,
        lifecycle_status="ACTIVE",
    )

    db.add(serial)
    db.commit()

    return product, lot, serial


# ==========================================
# COMMON TEST INPUT
# ==========================================

def valid_identity_input():

    return {
        "gtin": "01234567890128",
        "serial_number": "SERIAL-001",
        "batch_number": "BATCH-001",
        "expiry_date": "2027-12-31",
    }


# ==========================================
# TEST 1 - VALID PRODUCT
# ==========================================

def test_valid_product_identity(db_session):

    create_test_product(db_session)

    result = identify_product(
        event=valid_identity_input(),
        db=db_session,
    )

    assert result["status"] == "IDENTITY_RESOLVED"
    assert result["gtin"] == "01234567890128"
    assert result["serial_number"] == "SERIAL-001"
    assert result["reason_codes"] == []


# ==========================================
# TEST 2 - UNKNOWN GTIN
# ==========================================

def test_unknown_gtin(db_session):

    create_test_product(db_session)

    event = valid_identity_input()
    event["gtin"] = "09999999999999"

    result = identify_product(
        event=event,
        db=db_session,
    )

    assert result["status"] == "UNRESOLVED"
    assert "UNKNOWN_GTIN" in result["reason_codes"]


# ==========================================
# TEST 3 - UNKNOWN BATCH
# ==========================================

def test_unknown_batch(db_session):

    create_test_product(db_session)

    event = valid_identity_input()
    event["batch_number"] = "UNKNOWN-BATCH"

    result = identify_product(
        event=event,
        db=db_session,
    )

    assert result["status"] == "REVIEW_REQUIRED"
    assert "UNKNOWN_BATCH" in result["reason_codes"]


# ==========================================
# TEST 4 - EXPIRY MISMATCH
# ==========================================

def test_expiry_mismatch(db_session):

    create_test_product(db_session)

    event = valid_identity_input()
    event["expiry_date"] = "2028-12-31"

    result = identify_product(
        event=event,
        db=db_session,
    )

    assert result["status"] == "REVIEW_REQUIRED"
    assert "EXPIRY_MISMATCH" in result["reason_codes"]


# ==========================================
# TEST 5 - UNKNOWN SERIAL
# ==========================================

def test_unknown_serial(db_session):

    create_test_product(db_session)

    event = valid_identity_input()
    event["serial_number"] = "UNKNOWN-SERIAL"

    result = identify_product(
        event=event,
        db=db_session,
    )

    assert result["status"] == "REVIEW_REQUIRED"
    assert "UNKNOWN_SERIAL" in result["reason_codes"]
