
from sqlalchemy.orm import Session

from backend.repositories.pharma_repository import ProductRepository


VALID_STATUSES = {
    "ACTIVE",
    "INACTIVE",
    "DISCONTINUED",
}

# Allowed status transitions.
ALLOWED_TRANSITIONS = {
    "ACTIVE": {"INACTIVE", "DISCONTINUED"},
    "INACTIVE": {"ACTIVE", "DISCONTINUED"},
    "DISCONTINUED": set(),
}


def update_product_status(
    db: Session,
    gtin: str,
    new_status: str,
):
    """
    Update a product's lifecycle status.

    Historical product, batch and serial records are preserved.
    """

    gtin = str(gtin).strip()
    new_status = str(new_status).strip().upper()

    if len(gtin) != 14 or not gtin.isdigit():
        raise ValueError("GTIN must contain exactly 14 digits")

    if new_status not in VALID_STATUSES:
        raise ValueError(
            f"Invalid status. Allowed values: {sorted(VALID_STATUSES)}"
        )

    product = ProductRepository.get_by_gtin(db, gtin)

    if not product:
        raise ValueError(f"Product not found for GTIN {gtin}")

    current_status = str(product.status).upper()

    if current_status not in VALID_STATUSES:
        raise ValueError(
            f"Product has an unsupported current status: {current_status}"
        )

    if current_status == new_status:
        return product

    allowed = ALLOWED_TRANSITIONS[current_status]

    if new_status not in allowed:
        raise ValueError(
            f"Cannot change product status from "
            f"{current_status} to {new_status}"
        )

    product.status = new_status
    db.flush()

    return product
