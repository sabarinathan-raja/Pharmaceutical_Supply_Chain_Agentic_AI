
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.database.connection import get_db
from backend.core.security import get_current_user
from backend.core.permissions import require_roles

from backend.domain.services.security_monitoring_service import (
    get_authentication_security_report,
)

from backend.domain.services.audit_integrity_service import (
    verify_authentication_audit_integrity,
)


router = APIRouter(
    prefix="/api/v1/security",
    tags=["Security Monitoring"],
)


@router.get("/authentication-report")
def authentication_report(
    current_user=Depends(
        require_roles("ADMIN", "SECURITY_ANALYST")
    ),
    db: Session = Depends(get_db),
):
    return get_authentication_security_report(db)


@router.get("/audit-integrity")
def audit_integrity(
    current_user=Depends(
        require_roles("ADMIN", "SECURITY_ANALYST")
    ),
    db: Session = Depends(get_db),
):
    return verify_authentication_audit_integrity(db)
