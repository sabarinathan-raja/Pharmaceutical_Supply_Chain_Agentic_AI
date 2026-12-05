
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.database.connection import get_db
from backend.domain.services.product_lifecycle_service import (
    update_product_status,
)
from backend.domain.services.product_master_service import (
    register_product,
    register_lot_batch,
    register_serialized_items,
    get_product_master,
)
from backend.core.permissions import (
    require_permission,
    require_roles,
)


router = APIRouter(
    prefix="/api/v1/products",
    tags=["Product Master"],
)


# ======================================
# REQUEST SCHEMAS
# ======================================

class ProductCreateRequest(BaseModel):
    gtin: str = Field(min_length=14, max_length=14)
    product_name: str = Field(min_length=1, max_length=255)
    market: str | None = None
    profile_id: str | None = None


class BatchCreateRequest(BaseModel):
    gtin: str
    batch_no: str = Field(min_length=1, max_length=128)
    expiry_date: date
    source: str | None = None
    effective_from: date | None = None


class SerialCreateRequest(BaseModel):
    gtin: str
    batch_no: str
    serial_numbers: list[str] = Field(min_length=1)


class ProductStatusUpdateRequest(BaseModel):
    status: str


# ======================================
# DATABASE TRANSACTION HELPER
# ======================================

def commit_or_rollback(db: Session):
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


# ======================================
# 1. REGISTER PRODUCT
# ADMIN ONLY
# ======================================

@router.post("")
def create_product(
    request: ProductCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_roles("ADMIN")),
):
    try:
        product = register_product(
            db=db,
            gtin=request.gtin,
            product_name=request.product_name,
            market=request.market,
            profile_id=request.profile_id,
        )

        commit_or_rollback(db)

        return {
            "status": "SUCCESS",
            "message": "Product registered successfully",
            "data": {
                "product_id": product.product_id,
                "gtin": product.gtin,
                "product_name": product.product_name,
                "market": product.market,
                "status": product.status,
            },
        }

    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# ======================================
# 2. REGISTER BATCH
# ADMIN ONLY
# ======================================

@router.post("/batches")
def create_batch(
    request: BatchCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_roles("ADMIN")),
):
    try:
        batch = register_lot_batch(
            db=db,
            gtin=request.gtin,
            batch_no=request.batch_no,
            expiry_date=request.expiry_date,
            source=request.source,
            effective_from=request.effective_from,
        )

        commit_or_rollback(db)

        return {
            "status": "SUCCESS",
            "message": "Batch registered successfully",
            "data": {
                "batch_id": batch.lot_id,
                "product_id": batch.product_id,
                "batch_no": batch.batch_no,
                "expiry_date": batch.expiry_date,
            },
        }

    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# ======================================
# 3. REGISTER SERIAL NUMBERS
# ADMIN / SERIALIZATION
# ======================================

@router.post("/serials")
def create_serials(
    request: SerialCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_roles("ADMIN", "SERIALIZATION")
    ),
):
    try:
        items = register_serialized_items(
            db=db,
            gtin=request.gtin,
            batch_no=request.batch_no,
            serial_numbers=request.serial_numbers,
        )

        commit_or_rollback(db)

        return {
            "status": "SUCCESS",
            "message": "Serial numbers registered successfully",
            "registered_count": len(items),
            "serial_numbers": [
                item.serial for item in items
            ],
        }

    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# ======================================
# 4. GET PRODUCT MASTER
# PRODUCT:READ
# ======================================

@router.get("/{gtin}")
def read_product_master(
    gtin: str,
    db: Session = Depends(get_db),
    current_user=Depends(
        require_permission("product:read")
    ),
):
    try:
        product = get_product_master(
            db=db,
            gtin=gtin,
        )

        if not product:
            raise HTTPException(
                status_code=404,
                detail="Product not found",
            )

        return {
            "status": "SUCCESS",
            "data": product,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# ======================================
# 5. UPDATE PRODUCT STATUS
# ADMIN ONLY
# ======================================

@router.patch("/{gtin}/status")
def change_product_status(
    gtin: str,
    request: ProductStatusUpdateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_roles("ADMIN")),
):
    try:
        product = update_product_status(
            db=db,
            gtin=gtin,
            new_status=request.status,
        )

        commit_or_rollback(db)

        return {
            "status": "SUCCESS",
            "message": "Product status updated successfully",
            "data": {
                "gtin": product.gtin,
                "product_name": product.product_name,
                "previous_or_current_status": product.status,
            },
        }

    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc
