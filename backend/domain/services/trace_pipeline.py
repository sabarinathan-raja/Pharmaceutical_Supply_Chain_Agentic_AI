
from backend.agents.traceability_agent import reconstruct_trace


def run_traceability(identity_result: dict, events: list):
    """
    Run A03 Traceability Agent after successful
    A02 Product Identity resolution.
    """

    if not isinstance(identity_result, dict):
        return {
            "agent": "A03_TRACEABILITY",
            "status": "INVALID_IDENTITY_RESULT",
            "message": "Identity result must be a dictionary",
        }

    identity_status = identity_result.get("status")

    if identity_status != "IDENTITY_RESOLVED":
        return {
            "agent": "A03_TRACEABILITY",
            "status": "IDENTITY_NOT_RESOLVED",
            "message": "Traceability skipped",
            "identity_result": identity_result,
        }

    serial_number = identity_result.get("serial_number")

    if not serial_number:
        return {
            "agent": "A03_TRACEABILITY",
            "status": "INVALID_IDENTITY_RESULT",
            "message": "Serial number is missing from identity result",
            "identity_result": identity_result,
        }

    if not isinstance(events, list):
        return {
            "agent": "A03_TRACEABILITY",
            "status": "INVALID_EVENTS",
            "message": "Events must be provided as a list",
        }

    trace_result = reconstruct_trace(
        serial_number=serial_number,
        events=events,
    )

    return {
        "agent": "A03_TRACEABILITY",
        "status": trace_result.get("status", "UNKNOWN"),
        "serial_number": serial_number,
        "identity_result": identity_result,
        "traceability_result": trace_result,
    }
