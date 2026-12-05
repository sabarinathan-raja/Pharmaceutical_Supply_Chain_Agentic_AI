
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database.models import (
    Product,
    LotBatch,
    SerializedItem,
)

from backend.repositories.pharma_repository import (
    ProductRepository,
    LotBatchRepository,
    SerializedItemRepository,
)


def validate_gtin(gtin: str):
    """Validate a 14-digit GTIN."""

    if not gtin:
        raise ValueError("GTIN is required")

    gtin = str(gtin).strip()

    if len(gtin) != 14 or not gtin.isdigit():
        raise ValueError("GTIN must contain exactly 14 digits")

    return gtin


def validate_required_text(value: str, field_name: str):
    """Validate required text fields."""

    if not value or not str(value).strip():
        raise ValueError(f"{field_name} is required")

    return str(value).strip()


def register_product(
    db: Session,
    gtin: str,
    product_name: str,
    market: str | None = None,
    profile_id: str | None = None,
):
    """
    Register a new pharmaceutical product.
    Does not commit; transaction ownership stays with the caller.
    """

    gtin = validate_gtin(gtin)
    product_name = validate_required_text(
        product_name,
        "Product name"
    )

    existing = ProductRepository.get_by_gtin(db, gtin)

    if existing:
        raise ValueError(
            f"Product with GTIN {gtin} already exists"
        )

    try:
        with db.begin_nested():

            product = ProductRepository.create(
                db,
                {
                    "gtin": gtin,
                    "product_name": product_name,
                    "market": market,
                    "profile_id": profile_id,
                    "status": "ACTIVE",
                }
            )

            db.flush()

        return product

    except IntegrityError as exc:
        raise ValueError(
            "Product registration failed due to duplicate data"
        ) from exc


def register_lot_batch(
    db: Session,
    gtin: str,
    batch_no: str,
    expiry_date: date,
    source: str | None = None,
    effective_from: date | None = None,
):
    """
    Register a batch under an existing product.
    Batch lookup is scoped to its product.
    """

    gtin = validate_gtin(gtin)
    batch_no = validate_required_text(
        batch_no,
        "Batch number"
    )

    product = ProductRepository.get_by_gtin(db, gtin)

    if not product:
        raise ValueError(
            f"No product found for GTIN {gtin}"
        )

    if product.status != "ACTIVE":
        raise ValueError(
            "Cannot register a batch for an inactive product"
        )

    if not isinstance(expiry_date, date):
        raise ValueError("A valid expiry_date is required")

    existing_batch = db.scalar(
        select(LotBatch).where(
            LotBatch.product_id == product.product_id,
            LotBatch.batch_no == batch_no,
        )
    )

    if existing_batch:
        raise ValueError(
            f"Batch {batch_no} already exists for this product"
        )

    try:
        with db.begin_nested():

            batch = LotBatchRepository.create(
                db,
                {
                    "product_id": product.product_id,
                    "batch_no": batch_no,
                    "expiry_date": expiry_date,
                    "source": source,
                    "effective_from": effective_from,
                }
            )

            db.flush()

        return batch

    except IntegrityError as exc:
        raise ValueError(
            "Batch registration failed due to duplicate data"
        ) from exc


def register_serialized_items(
    db: Session,
    gtin: str,
    batch_no: str,
    serial_numbers: list[str],
):
    """
    Register multiple serial numbers for one product batch.
    Validates all serials before inserting any of them.
    """

    gtin = validate_gtin(gtin)

    batch_no = validate_required_text(
        batch_no,
        "Batch number"
    )

    if not serial_numbers:
        raise ValueError(
            "At least one serial number is required"
        )

    # 1. Retrieve product before accessing its attributes.
    product = ProductRepository.get_by_gtin(db, gtin)

    if not product:
        raise ValueError(
            f"No product found for GTIN {gtin}"
        )

    # 2. Validate product status.
    if product.status != "ACTIVE":
        raise ValueError(
            "Cannot register serial numbers for an inactive "
            "or discontinued product"
        )

    # 3. Verify the requested batch belongs to this product.
    batch = db.scalar(
        select(LotBatch).where(
            LotBatch.product_id == product.product_id,
            LotBatch.batch_no == batch_no,
        )
    )

    if not batch:
        raise ValueError(
            f"Batch {batch_no} does not exist for GTIN {gtin}"
        )

    # 4. Normalize serial numbers.
    normalized_serials = [
        validate_required_text(serial, "Serial number")
        for serial in serial_numbers
    ]

    # 5. Reject duplicates within the same request.
    if len(normalized_serials) != len(set(normalized_serials)):
        raise ValueError(
            "Duplicate serial numbers found in the request"
        )

    # 6. Check existing serials before inserting anything.
    for serial in normalized_serials:
        existing = SerializedItemRepository.get_by_gtin_serial(
            db,
            gtin,
            serial
        )

        if existing:
            raise ValueError(
                f"Serial number {serial} already exists"
            )

    # 7. Insert all serials atomically.
    created_items = []

    try:
        with db.begin_nested():

            for serial in normalized_serials:
                item = SerializedItemRepository.create(
                    db,
                    {
                        "gtin": gtin,
                        "serial": serial,
                        "lot_id": batch.lot_id,
                        "lifecycle_status": "UNKNOWN",
                    }
                )

                created_items.append(item)

            db.flush()

        return created_items

    except IntegrityError as exc:
        raise ValueError(
            "Serial registration failed due to duplicate data"
        ) from exc


def get_product_master(
    db: Session,
    gtin: str,
):
    """Retrieve product, its batches and registered serials."""

    gtin = validate_gtin(gtin)

    product = ProductRepository.get_by_gtin(db, gtin)

    if not product:
        return None

    batches = db.scalars(
        select(LotBatch).where(
            LotBatch.product_id == product.product_id
        )
    ).all()

    batch_details = []

    for batch in batches:

        serial_items = db.scalars(
            select(SerializedItem).where(
                SerializedItem.lot_id == batch.lot_id
            )
        ).all()

        batch_details.append({
            "batch_id": batch.lot_id,
            "batch_no": batch.batch_no,
            "expiry_date": batch.expiry_date,
            "source": batch.source,
            "serial_numbers": [
                item.serial for item in serial_items
            ],
        })

    return {
        "product_id": product.product_id,
        "gtin": product.gtin,
        "product_name": product.product_name,
        "market": product.market,
        "profile_id": product.profile_id,
        "status": product.status,
        "batches": batch_details,
    }
