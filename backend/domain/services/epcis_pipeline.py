
"""
EPCIS Pipeline Integration.

Connects:
- EPCIS Inbox
- Unified EPCIS processing service
- Retry processing
- Dead Letter Queue replay
- Fencing token ownership validation

Partner identity and event version are read from
Inbox/DLQ by the reliability service.
"""

from sqlalchemy import select

from backend.domain.services.epcis_reliability import (
    engine,
    epcis_inbox,
    epcis_dlq,
    process_event,
    replay_dlq_event,
)

from backend.domain.services.epcis_processing_service import (
    build_epcis_processor,
)


# ==================================================
# PROCESS INBOX EVENT
# ==================================================

def process_inbox_event(
    idempotency_key: str,
    fencing_token: int | None = None,
):
    """
    Process one Inbox event through unified processor.

    Reliability service supplies:
        partner_id
        event_version

    Retry worker supplies:
        fencing_token

    Fencing token ensures that a stale worker
    cannot overwrite a newer worker's DB state.
    """

    with engine.connect() as connection:

        row = connection.execute(
            select(
                epcis_inbox.c.idempotency_key,
                epcis_inbox.c.status,
            ).where(
                epcis_inbox.c.idempotency_key
                == idempotency_key
            )
        ).mappings().one_or_none()

    if row is None:
        raise ValueError(
            "EPCIS inbox event not found"
        )

    processor = build_epcis_processor()

    return process_event(
        idempotency_key=idempotency_key,
        processor=processor,
        max_retries=3,
        fencing_token=fencing_token,
    )


# ==================================================
# PROCESS DLQ EVENT
# ==================================================

def process_dlq_event(
    dlq_id: str,
):
    """
    Replay one eligible DLQ event.

    Original partner_id and event_version
    are restored by replay_dlq_event().
    """

    with engine.connect() as connection:

        row = connection.execute(
            select(
                epcis_dlq.c.dlq_id,
                epcis_dlq.c.status,
            ).where(
                epcis_dlq.c.dlq_id == dlq_id
            )
        ).mappings().one_or_none()

    if row is None:
        raise ValueError(
            "DLQ event not found"
        )

    processor = build_epcis_processor()

    return replay_dlq_event(
        dlq_id=dlq_id,
        processor=processor,
    )
