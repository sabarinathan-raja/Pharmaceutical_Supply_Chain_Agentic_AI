
import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base
from backend.database.models import AuditEvent
from backend.domain.services.audit_service import (
    record_authentication_event,
)


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=engine)

    db = TestingSession()

    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_login_success_audit(db_session):
    event = record_authentication_event(
        db=db_session,
        actor="USR-TEST001",
        action="AUTH_LOGIN_SUCCESS",
        details={"result": "SUCCESS"},
    )

    db_session.commit()

    assert event.action == "AUTH_LOGIN_SUCCESS"
    assert event.actor == "USR-TEST001"
    assert event.event_hash
    assert event.prev_hash is None


def test_login_failed_audit(db_session):
    event = record_authentication_event(
        db=db_session,
        actor="USR-TEST001",
        action="AUTH_LOGIN_FAILED",
        details={"reason": "INVALID_CREDENTIALS"},
    )

    db_session.commit()

    assert event.action == "AUTH_LOGIN_FAILED"
    assert event.details["reason"] == "INVALID_CREDENTIALS"


def test_account_locked_audit(db_session):
    event = record_authentication_event(
        db=db_session,
        actor="USR-TEST001",
        action="AUTH_ACCOUNT_LOCKED",
        details={
            "failed_attempts": 5,
            "lockout_minutes": 15,
        },
    )

    db_session.commit()

    assert event.action == "AUTH_ACCOUNT_LOCKED"
    assert event.details["failed_attempts"] == 5


def test_audit_hash_chain(db_session):
    first = record_authentication_event(
        db_session,
        "USR-TEST001",
        "AUTH_LOGIN_SUCCESS",
    )

    db_session.commit()

    second = record_authentication_event(
        db_session,
        "USR-TEST001",
        "AUTH_LOGOUT_SUCCESS",
    )

    db_session.commit()

    assert second.prev_hash == first.event_hash
    assert second.event_hash != first.event_hash


def test_invalid_authentication_action_rejected(db_session):
    with pytest.raises(ValueError):
        record_authentication_event(
            db_session,
            "USR-TEST001",
            "INVALID_ACTION",
        )
