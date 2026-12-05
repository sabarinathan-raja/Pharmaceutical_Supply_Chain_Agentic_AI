
import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import Base

from backend.domain.services.audit_service import (
    record_authentication_event,
)

from backend.domain.services.security_monitoring_service import (
    get_authentication_security_report,
)

from backend.domain.services.audit_integrity_service import (
    verify_authentication_audit_integrity,
)


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=engine)

    db = TestingSessionLocal()

    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_detect_repeated_failed_logins(db_session):

    for _ in range(3):
        record_authentication_event(
            db=db_session,
            actor="USR-MONITOR-001",
            action="AUTH_LOGIN_FAILED",
            details={
                "reason": "INVALID_CREDENTIALS"
            },
        )

    db_session.commit()

    report = get_authentication_security_report(
        db_session,
        window_minutes=15,
        failure_threshold=3,
    )

    assert report["total_failed_logins"] == 3

    assert report[
        "accounts_with_suspicious_activity"
    ] == 1

    assert report["suspicious_accounts"][0]["risk_level"] == "MEDIUM"


def test_authentication_audit_integrity(db_session):

    record_authentication_event(
        db=db_session,
        actor="USR-MONITOR-002",
        action="AUTH_LOGIN_SUCCESS",
        details={"result": "SUCCESS"},
    )

    db_session.commit()

    result = verify_authentication_audit_integrity(
        db_session
    )

    assert result["status"] == "VALID"

    assert result["checked_auth_events"] == 1

    assert result["invalid_event_count"] == 0
