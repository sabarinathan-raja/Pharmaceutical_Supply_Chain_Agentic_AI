
from backend.database.connection import create_database_tables

from backend.domain.services.epcis_reliability import (
    initialize_reliability_tables,
)

from backend.domain.services.epcis_correction_service import (
    initialize_correction_table,
)

from backend.domain.services.epcis_correction_audit import (
    initialize_audit_table,
)


def initialize_database():
    """
    Initialize all application and EPCIS support tables.
    Existing tables and records are preserved.
    """

    # 1. Create application tables.
    create_database_tables()

    # 2. Create EPCIS reliability tables.
    reliability_result = initialize_reliability_tables()

    # 3. Create EPCIS correction table.
    correction_result = initialize_correction_table()

    # 4. Create EPCIS correction audit table.
    correction_audit_result = initialize_audit_table()

    return {
        "status": "SUCCESS",
        "message": (
            "Pharmaceutical Supply Chain database initialized"
        ),
        "reliability": reliability_result,
        "correction": correction_result,
        "correction_audit": correction_audit_result,
    }


if __name__ == "__main__":
    result = initialize_database()
    print(result)
