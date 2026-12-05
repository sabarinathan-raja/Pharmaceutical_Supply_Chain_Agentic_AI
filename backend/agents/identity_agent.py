
"""
A02 - Product Identity Agent

Responsibilities:
1. Extract GTIN and serial number from EPCIS SGTIN identifiers.
2. Resolve product using GTIN.
3. Verify product status.
4. Resolve batch number.
5. Verify expiry date.
6. Verify serialized item.
7. Return identity findings and reason codes.

Database:
- Product
- LotBatch
- SerializedItem
"""

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database.connection import SessionLocal

from backend.database.models import (
    Product,
    LotBatch,
    SerializedItem,
)

from backend.domain.services.epc_identifier_service import (
    extract_epc_list,
)


# ==================================================
# DATE HELPER
# ==================================================

def parse_expiry_date(value):

    if value is None:
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    if isinstance(value, str):
        return date.fromisoformat(value)

    raise ValueError("Invalid expiry date format")


# ==================================================
# EPC IDENTIFIER EXTRACTION
# ==================================================

def extract_identity_from_event(event: dict) -> dict:
    """
    Extract GTIN and serial number from EPCIS event data.

    Supports:
    - epcList
    - epc_list
    - Direct GTIN and serial_number fields
    """

    gtin = event.get("gtin")
    serial = event.get("serial_number")

    epc_list = (
        event.get("epcList")
        or event.get("epc_list")
        or []
    )

    extraction_result = {
        "identifiers": [],
        "unsupported": [],
        "count": 0,
    }

    if epc_list:
        extraction_result = extract_epc_list(epc_list)

        identifiers = extraction_result["identifiers"]

        if len(identifiers) == 1:
            gtin = gtin or identifiers[0]["gtin"]
            serial = serial or identifiers[0]["serial_number"]

        elif len(identifiers) > 1:
            return {
                "status": "REVIEW_REQUIRED",
                "reason": (
                    "Multiple SGTIN identifiers found. "
                    "Each serialized item must be assessed separately."
                ),
                "reason_codes": [
                    "MULTIPLE_IDENTIFIERS_FOUND"
                ],
                "identifiers": identifiers,
                "unsupported": extraction_result["unsupported"],
            }

    return {
        "status": "EXTRACTED" if gtin and serial else "INCOMPLETE",
        "gtin": gtin,
        "serial_number": serial,
        "identifiers": extraction_result["identifiers"],
        "unsupported": extraction_result["unsupported"],
    }


# ==================================================
# PRODUCT IDENTITY AGENT
# ==================================================

def identify_product(
    event: dict,
    db: Session | None = None,
):
    """
    Resolve product identity using EPCIS identifiers
    and Product Master database records.
    """

    if not isinstance(event, dict):
        raise ValueError(
            "Identity input must be a dictionary"
        )

    # ----------------------------------------------
    # 1. Extract GTIN and Serial Number
    # ----------------------------------------------

    extraction = extract_identity_from_event(event)

    if extraction["status"] == "REVIEW_REQUIRED":
        return extraction

    gtin = extraction.get("gtin")
    serial = extraction.get("serial_number")

    batch = event.get("batch_number")
    expiry = event.get("expiry_date")

    findings = []
    reason_codes = []

    if not gtin:
        return {
            "status": "REVIEW_REQUIRED",
            "findings": ["GTIN could not be extracted"],
            "reason_codes": ["GTIN_MISSING"],
            "identifier_extraction": extraction,
        }

    if not serial:
        return {
            "status": "REVIEW_REQUIRED",
            "findings": ["Serial number could not be extracted"],
            "reason_codes": ["SERIAL_NUMBER_MISSING"],
            "identifier_extraction": extraction,
        }

    if not batch:
        return {
            "status": "REVIEW_REQUIRED",
            "findings": ["Batch number is missing"],
            "reason_codes": ["BATCH_NUMBER_MISSING"],
            "identifier_extraction": extraction,
        }

    if not expiry:
        return {
            "status": "REVIEW_REQUIRED",
            "findings": ["Expiry date is missing"],
            "reason_codes": ["EXPIRY_DATE_MISSING"],
            "identifier_extraction": extraction,
        }

    try:
        expiry_date = parse_expiry_date(expiry)

    except (ValueError, TypeError):
        return {
            "status": "REVIEW_REQUIRED",
            "findings": ["Invalid expiry date"],
            "reason_codes": ["INVALID_EXPIRY_DATE"],
            "identifier_extraction": extraction,
        }

    # ----------------------------------------------
    # 2. Open Database Session
    # ----------------------------------------------

    own_session = db is None
    session = db or SessionLocal()

    try:

        # ==========================================
        # 3. RESOLVE PRODUCT USING GTIN
        # ==========================================

        product = session.scalar(
            select(Product).where(
                Product.gtin == gtin
            )
        )

        if not product:
            return {
                "status": "UNRESOLVED",
                "gtin": gtin,
                "serial_number": serial,
                "findings": [
                    "Product GTIN not found"
                ],
                "reason_codes": [
                    "UNKNOWN_GTIN"
                ],
                "identifier_extraction": extraction,
            }

        # ==========================================
        # 4. CHECK PRODUCT STATUS
        # ==========================================

        if product.status != "ACTIVE":

            findings.append(
                "Product is not active"
            )

            reason_codes.append(
                "PRODUCT_NOT_ACTIVE"
            )

        # ==========================================
        # 5. RESOLVE BATCH
        # ==========================================

        lot = session.scalar(
            select(LotBatch).where(
                LotBatch.product_id == product.product_id,
                LotBatch.batch_no == batch,
            )
        )

        if not lot:

            findings.append(
                "Batch not found for this product"
            )

            reason_codes.append(
                "UNKNOWN_BATCH"
            )

        else:

            # ======================================
            # 6. CHECK EXPIRY DATE
            # ======================================

            if lot.expiry_date != expiry_date:

                findings.append(
                    "Expiry date mismatch"
                )

                reason_codes.append(
                    "EXPIRY_MISMATCH"
                )

            # ======================================
            # 7. CHECK SERIAL NUMBER
            # ======================================

            serialized_item = session.scalar(
                select(SerializedItem).where(
                    SerializedItem.gtin == gtin,
                    SerializedItem.serial == serial,
                )
            )

            if not serialized_item:

                findings.append(
                    "Serial not registered in master data"
                )

                reason_codes.append(
                    "UNKNOWN_SERIAL"
                )

            elif serialized_item.lot_id != lot.lot_id:

                findings.append(
                    "Serial number is associated with a different batch"
                )

                reason_codes.append(
                    "SERIAL_BATCH_MISMATCH"
                )

            elif serialized_item.lifecycle_status != "ACTIVE":

                findings.append(
                    "Serialized item is not active"
                )

                reason_codes.append(
                    "SERIAL_NOT_ACTIVE"
                )

        # ==========================================
        # 8. FINAL IDENTITY RESULT
        # ==========================================

        if reason_codes:

            return {
                "status": "REVIEW_REQUIRED",
                "product_name": product.product_name,
                "gtin": gtin,
                "serial_number": serial,
                "batch_number": batch,
                "expiry_date": expiry_date.isoformat(),
                "findings": findings,
                "reason_codes": reason_codes,
                "identifier_extraction": extraction,
            }

        return {
            "status": "IDENTITY_RESOLVED",
            "product_name": product.product_name,
            "gtin": gtin,
            "serial_number": serial,
            "batch_number": batch,
            "expiry_date": expiry_date.isoformat(),
            "findings": [],
            "reason_codes": [],
            "identifier_extraction": extraction,
        }

    finally:

        if own_session:
            session.close()
