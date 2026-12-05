
import json
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    MetaData,
    Table,
    Column,
    String,
    Text,
    DateTime,
    insert,
    select,
)

from backend.domain.services.epcis_reliability import engine


metadata = MetaData()

epcis_correction_audit = Table(
    "epcis_correction_audit",
    metadata,
    Column("audit_id", String(36), primary_key=True),
    Column("correction_id", String(64), nullable=False, index=True),
    Column("action", String(50), nullable=False),
    Column("actor", String(128), nullable=True),
    Column("reason", Text, nullable=True),
    Column("details", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


def initialize_audit_table():
    metadata.create_all(engine)

    return {
        "status": "READY",
        "table": "epcis_correction_audit",
    }


def record_correction_audit(
    correction_id: str,
    action: str,
    actor: str | None = None,
    reason: str | None = None,
    details: dict | None = None,
):
    if not correction_id:
        raise ValueError("correction_id is required")

    if not action:
        raise ValueError("action is required")

    initialize_audit_table()

    audit_record = {
        "audit_id": str(uuid4()),
        "correction_id": correction_id,
        "action": action,
        "actor": actor,
        "reason": reason,
        "details": json.dumps(
            details or {},
            ensure_ascii=False,
            default=str,
        ),
        "created_at": datetime.now(timezone.utc),
    }

    with engine.begin() as connection:
        connection.execute(
            insert(epcis_correction_audit).values(**audit_record)
        )

    return audit_record


def get_correction_audit(correction_id: str):
    initialize_audit_table()

    with engine.connect() as connection:
        rows = connection.execute(
            select(epcis_correction_audit)
            .where(
                epcis_correction_audit.c.correction_id == correction_id
            )
            .order_by(epcis_correction_audit.c.created_at.asc())
        ).mappings().all()

    results = []

    for row in rows:
        item = dict(row)

        try:
            item["details"] = json.loads(item["details"] or "{}")
        except json.JSONDecodeError:
            item["details"] = {}

        results.append(item)

    return results
