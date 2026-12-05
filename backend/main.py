import asyncio
import logging
import os

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import (
    FastAPI,
    Depends,
    HTTPException,
    status,
)

from sqlalchemy.orm import Session
from langgraph.types import Command

from backend.database.connection import get_db
from backend.database.models import InvestigationCase

from backend.api.schemas import (
    InvestigationCreateRequest,
    InvestigationRunRequest,
    HumanReviewRequest,
)

from backend.api.events import router as events_router
from backend.api.auth import router as auth_router
from backend.api.security_monitoring import (
    router as security_router,
)
from backend.api.product_master import (
    router as product_master_router,
)

from backend.repositories.pharma_repository import (
    InvestigationRepository,
    EvidenceRepository,
    HumanDecisionRepository,
    AuditRepository,
)

from backend.orchestration.checkpointer import (
    checkpoint_manager,
)

from backend.orchestration.graph import (
    build_pharma_graph,
)

from backend.domain.services.epcis_pipeline import (
    process_dlq_event,
)

from backend.domain.services.epcis_retry_worker import (
    get_retry_worker_stats,
    process_pending_retries,
)

from backend.core.rate_limit import (
    check_redis_health,
    limiter,
)

from backend.core.permissions import (
    require_permission,
    normalize_role,
)

from backend.core.security_headers import (
    SecurityHeadersMiddleware,
)

from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler


# ==================================================
# LOGGING
# ==================================================

logger = logging.getLogger(__name__)


# ==================================================
# EPCIS RETRY WORKER CONFIGURATION
# ==================================================

EPCIS_WORKER_INTERVAL_SECONDS = max(
    10,
    int(
        os.getenv(
            "EPCIS_WORKER_INTERVAL_SECONDS",
            "30",
        )
    ),
)

EPCIS_WORKER_BATCH_SIZE = max(
    1,
    min(
        100,
        int(
            os.getenv(
                "EPCIS_WORKER_BATCH_SIZE",
                "20",
            )
        )
    ),
)


# ==================================================
# EPCIS AUTOMATIC RETRY WORKER
# ==================================================

async def epcis_retry_worker_loop(app: FastAPI):
    """
    Background EPCIS retry worker.

    Responsibilities:
    - Process pending retry events.
    - Recover stale RECEIVED events.
    - Recover expired PROCESSING leases.
    - Use existing fencing-token protection.
    - Respect existing retry processing logic.
    """

    logger.info(
        "EPCIS automatic retry worker started"
    )

    app.state.epcis_retry_worker_status = "RUNNING"

    while True:

        try:

            result = await asyncio.to_thread(
                process_pending_retries,
                limit=EPCIS_WORKER_BATCH_SIZE,
            )

            app.state.epcis_retry_worker_last_result = result

            app.state.epcis_retry_worker_last_run = (
                datetime.now(timezone.utc).isoformat()
            )

            app.state.epcis_retry_worker_status = "RUNNING"

            logger.info(
                "EPCIS retry worker cycle completed: %s",
                result,
            )

        except asyncio.CancelledError:

            logger.info(
                "EPCIS retry worker cancellation received"
            )

            raise

        except Exception:

            app.state.epcis_retry_worker_status = "DEGRADED"

            logger.exception(
                "EPCIS automatic retry worker cycle failed"
            )

        await asyncio.sleep(
            EPCIS_WORKER_INTERVAL_SECONDS
        )


# ==================================================
# APPLICATION LIFECYCLE
# ==================================================

@asynccontextmanager
async def lifespan(app: FastAPI):

    logger.info(
        "Starting Pharmaceutical Supply Chain API"
    )

    checkpointer = checkpoint_manager.initialize()

    app.state.pharma_app = build_pharma_graph(
        checkpointer
    )

    app.state.epcis_replay_processor = process_dlq_event

    app.state.epcis_retry_worker_status = "STARTING"
    app.state.epcis_retry_worker_last_result = None
    app.state.epcis_retry_worker_last_run = None

    worker_task = None

    try:

        # Start EPCIS retry worker in background.
        worker_task = asyncio.create_task(
            epcis_retry_worker_loop(app),
            name="epcis-retry-worker",
        )

        app.state.epcis_retry_worker_task = worker_task

        logger.info(
            "EPCIS retry worker background task created"
        )

        yield

    finally:

        # Graceful background worker shutdown.
        if worker_task is not None:

            worker_task.cancel()

            try:

                await worker_task

            except asyncio.CancelledError:

                logger.info(
                    "EPCIS retry worker stopped gracefully"
                )

        app.state.epcis_retry_worker_status = "STOPPED"

        checkpoint_manager.close()

        logger.info(
            "Pharmaceutical Supply Chain API shutdown completed"
        )


# ==================================================
# FASTAPI APPLICATION
# ==================================================

app = FastAPI(
    title="Pharmaceutical Supply Chain Agentic AI",
    description=(
        "Human-governed pharmaceutical "
        "supply chain intelligence platform"
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter

app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler,
)

app.add_middleware(
    SecurityHeadersMiddleware,
)


# ==================================================
# REGISTER ROUTERS
# ==================================================

app.include_router(events_router)
app.include_router(auth_router)
app.include_router(security_router)
app.include_router(product_master_router)


# ==================================================
# COMMON HELPERS
# ==================================================

def utc_now():

    return datetime.now(timezone.utc)


def generate_id(prefix: str):

    return f"{prefix}-{uuid4().hex[:12].upper()}"


def serialize_case(case: InvestigationCase):

    return {
        "case_id": case.case_id,
        "workflow_id": case.workflow_id,
        "trigger": case.trigger,
        "status": case.status,
        "product_gtin": case.product_gtin,
        "serial_number": case.serial_number,
        "shipment_id": case.shipment_id,
        "jurisdiction": case.jurisdiction,
        "risk_summary": case.risk_summary,
        "owner": case.owner,
        "created_at": (
            case.created_at.isoformat()
            if case.created_at
            else None
        ),
    }


def get_pharma_app():

    pharma_app = getattr(
        app.state,
        "pharma_app",
        None,
    )

    if pharma_app is None:

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Workflow engine is not initialized",
        )

    return pharma_app


# ==================================================
# HEALTH CHECK
# ==================================================

@app.get("/health")
def health_check():

    return {
        "status": "healthy",
        "service": "Pharmaceutical Supply Chain API",
        "timestamp": utc_now().isoformat(),
    }


# ==================================================
# READINESS CHECK
# ==================================================

@app.get("/ready")
def readiness_check():

    redis_health = check_redis_health()

    if redis_health["status"] != "healthy":

        raise HTTPException(
            status_code=503,
            detail={
                "status": "not_ready",
                "redis": redis_health,
            },
        )

    return {
        "status": "ready",
        "redis": redis_health,
    }


# ==================================================
# EPCIS RETRY WORKER HEALTH
# ==================================================

@app.get("/api/v1/epcis/retry-worker/health")
def epcis_retry_worker_health(
    current_user=Depends(
        require_permission("events:dlq:read")
    ),
):

    try:

        stats = get_retry_worker_stats()

        expired_leases = stats["expired_leases"]
        stale_received = stats.get("stale_received", 0)
        background_status = getattr(
            app.state,
            "epcis_retry_worker_status",
            "NOT_STARTED",
        )
        worker_task = getattr(
            app.state,
            "epcis_retry_worker_task",
            None,
        )
        last_run = getattr(
            app.state,
            "epcis_retry_worker_last_run",
            None,
        )
        last_result = getattr(
            app.state,
            "epcis_retry_worker_last_result",
            None,
        )

        task_running = worker_task is not None and not worker_task.done()
        has_cycle_errors = bool(
            isinstance(last_result, dict)
            and any(
                isinstance(item, dict) and item.get("status") == "ERROR"
                for item in last_result.get("results", [])
            )
        )
        worker_healthy = (
            background_status == "RUNNING"
            and task_running
            and last_run is not None
            and expired_leases == 0
            and stale_received == 0
            and not has_cycle_errors
        )
        worker_status = "HEALTHY" if worker_healthy else "DEGRADED"

        return {
            "status": worker_status,
            "service": "EPCIS Retry Worker",
            "metrics": stats,
            "worker": {
                "background_status": background_status,
                "task_running": task_running,
                "last_run": last_run,
                "last_result": last_result,
                "interval_seconds": (
                    EPCIS_WORKER_INTERVAL_SECONDS
                ),
                "batch_size": (
                    EPCIS_WORKER_BATCH_SIZE
                ),
            },
            "timestamp": utc_now().isoformat(),
        }

    except Exception as exc:

        logger.exception(
            "Could not retrieve EPCIS retry worker health"
        )

        raise HTTPException(
            status_code=503,
            detail={
                "status": "UNAVAILABLE",
                "service": "EPCIS Retry Worker",
                "message": "Could not retrieve worker metrics",
            },
        ) from exc


# ==================================================
# 1. CREATE INVESTIGATION
# ==================================================

@app.post(
    "/api/v1/investigations",
    status_code=status.HTTP_201_CREATED,
)
def create_investigation(
    request: InvestigationCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission("investigation:create")
    ),
):

    case_id = generate_id("CASE")
    workflow_id = generate_id("WF")

    actor_id = str(current_user.user_id)

    data = {
        "case_id": case_id,
        "workflow_id": workflow_id,
        "trigger": (
            request.description
            or "Manual investigation request"
        ),
        "status": "CREATED",
        "owner": actor_id,
        "product_gtin": request.product_gtin,
        "serial_number": request.serial_number,
        "shipment_id": request.shipment_id,
        "jurisdiction": request.jurisdiction,
    }

    try:

        case = InvestigationRepository.create(
            db,
            data,
        )

        AuditRepository.create(
            db=db,
            actor=actor_id,
            action="INVESTIGATION_CREATED",
            case_id=case_id,
            details={
                "workflow_id": workflow_id,
                "product_gtin": request.product_gtin,
                "serial_number": request.serial_number,
            },
        )

        db.commit()
        db.refresh(case)

        return {
            "message": "Investigation created",
            "case": serialize_case(case),
        }

    except Exception as exc:

        db.rollback()

        raise HTTPException(
            status_code=500,
            detail="Could not create investigation",
        ) from exc


# ==================================================
# 2. GET INVESTIGATION
# ==================================================

@app.get("/api/v1/investigations/{case_id}")
def get_investigation(
    case_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission("trace:read")
    ),
):

    case = InvestigationRepository.get_by_id(
        db,
        case_id,
    )

    if not case:

        raise HTTPException(
            status_code=404,
            detail="Investigation case not found",
        )

    return serialize_case(case)


# ==================================================
# 3. RUN INVESTIGATION WORKFLOW
# ==================================================

@app.post("/api/v1/investigations/{case_id}/run")
def run_investigation(
    case_id: str,
    request: InvestigationRunRequest,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission("investigation:run")
    ),
):

    case = InvestigationRepository.get_by_id(
        db,
        case_id,
    )

    if not case:

        raise HTTPException(
            status_code=404,
            detail="Investigation case not found",
        )

    pharma_app = get_pharma_app()

    config = {
        "configurable": {
            "thread_id": case.workflow_id,
        }
    }

    initial_state = {
        **request.workflow_input,
        "case_id": case.case_id,
        "workflow_id": case.workflow_id,
        "product_gtin": case.product_gtin,
        "serial_number": case.serial_number,
        "shipment_id": case.shipment_id,
        "jurisdiction": case.jurisdiction,
    }

    try:

        result = pharma_app.invoke(
            initial_state,
            config=config,
        )

        workflow_status = result.get(
            "status",
            "RUNNING",
        )

        case.status = workflow_status

        case.risk_summary = result.get(
            "risk_result",
            {},
        )

        evidence_items = result.get(
            "evidence_refs",
            [],
        )

        for evidence_ref in evidence_items:

            if isinstance(evidence_ref, dict):

                EvidenceRepository.create(
                    db,
                    {
                        **evidence_ref,
                        "case_id": case_id,
                    },
                )

        AuditRepository.create(
            db=db,
            actor=str(current_user.user_id),
            action="INVESTIGATION_WORKFLOW_EXECUTED",
            case_id=case_id,
            details={
                "workflow_id": case.workflow_id,
                "status": workflow_status,
            },
        )

        db.commit()

        return {
            "case_id": case_id,
            "workflow_id": case.workflow_id,
            "status": workflow_status,
            "result": result,
        }

    except Exception as exc:

        db.rollback()

        raise HTTPException(
            status_code=500,
            detail="Workflow execution failed",
        ) from exc


# ==================================================
# 4. GET INVESTIGATION EVIDENCE
# ==================================================

@app.get(
    "/api/v1/investigations/{case_id}/evidence"
)
def get_investigation_evidence(
    case_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission("evidence:read")
    ),
):

    case = InvestigationRepository.get_by_id(
        db,
        case_id,
    )

    if not case:

        raise HTTPException(
            status_code=404,
            detail="Investigation case not found",
        )

    evidence = EvidenceRepository.get_by_case(
        db,
        case_id,
    )

    return {
        "case_id": case_id,
        "evidence": [
            {
                "evidence_id": item.evidence_id,
                "source_type": item.source_type,
                "source_id": item.source_id,
                "version": item.version,
                "hash": item.hash,
                "claim_description": item.claim_description,
            }
            for item in evidence
        ],
    }


# ==================================================
# 5. HUMAN REVIEW
# ==================================================

@app.post(
    "/api/v1/investigations/{case_id}/review"
)
def submit_human_review(
    case_id: str,
    request: HumanReviewRequest,
    db: Session = Depends(get_db),
    reviewer=Depends(
        require_permission("review:submit")
    ),
):

    case = InvestigationRepository.get_by_id(
        db,
        case_id,
    )

    if not case:

        raise HTTPException(
            status_code=404,
            detail="Investigation case not found",
        )

    if case.status != "REVIEW_REQUIRED":

        raise HTTPException(
            status_code=409,
            detail="Case is not waiting for human review",
        )

    allowed_decisions = {
        "APPROVE",
        "REJECT",
        "REQUEST_EVIDENCE",
        "ESCALATE",
    }

    decision = request.decision.strip().upper()
    rationale = request.rationale.strip()

    if decision not in allowed_decisions:

        raise HTTPException(
            status_code=400,
            detail="Invalid review decision",
        )

    if not rationale:

        raise HTTPException(
            status_code=400,
            detail="Review rationale is required",
        )

    reviewer_id = str(reviewer.user_id)
    reviewer_role = normalize_role(reviewer)

    pharma_app = get_pharma_app()

    review_data = {
        "decision_id": generate_id("DEC"),
        "case_id": case_id,
        "actor": reviewer_id,
        "role": reviewer_role,
        "decision": decision,
        "rationale": rationale,
        "authorization_context": {
            "source": "JWT_AUTHENTICATED_USER",
            "authorization_verified": True,
        },
    }

    config = {
        "configurable": {
            "thread_id": case.workflow_id,
        }
    }

    try:

        HumanDecisionRepository.create(
            db,
            review_data,
        )

        AuditRepository.create(
            db=db,
            actor=reviewer_id,
            action="HUMAN_REVIEW_SUBMITTED",
            case_id=case_id,
            details={
                "decision": decision,
                "reviewer_role": reviewer_role,
                "rationale": rationale,
            },
        )

        # Resume the paused LangGraph workflow.
        result = pharma_app.invoke(
            Command(
                resume={
                    "decision": decision,
                    "reviewer_id": reviewer_id,
                    "reviewer_role": reviewer_role,
                    "rationale": rationale,
                    "reason": rationale,
                }
            ),
            config=config,
        )

        case.status = result.get(
            "status",
            "ESCALATED",
        )

        db.commit()

        return {
            "message": "Review recorded",
            "case_id": case_id,
            "decision": decision,
            "reviewer_id": reviewer_id,
            "reviewer_role": reviewer_role,
            "status": case.status,
        }

    except Exception as exc:

        db.rollback()

        raise HTTPException(
            status_code=500,
            detail="Review processing failed",
        ) from exc


# ==================================================
# APPLICATION INFORMATION
# ==================================================

@app.get("/")
def root():

    return {
        "application": (
            "Pharmaceutical Supply Chain Agentic AI"
        ),
        "version": "1.0.0",
        "status": "running",
        "docs": "/docs",
        "health": "/health",
        "readiness": "/ready",
    }