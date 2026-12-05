from datetime import datetime, timezone


# Configurable risk weights for MVP.
# These are illustrative, not clinically or regulatorily validated.
RISK_WEIGHTS = {
    "SERIAL_LOCATION_CONFLICT": 30,
    "DUPLICATE_COMMISSIONING": 30,
    "SERIAL_STATUS_CONFLICT": 25,
    "AGGREGATION_MISMATCH": 20,
    "ROUTE_DEVIATION": 15,
    "MISSING_CRITICAL_MILESTONE": 10,
    "PARTNER_SOURCE_MISMATCH": 30
}


def parse_time(value):
    dt = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if dt.tzinfo is None:
        raise ValueError("Timezone is required")

    return dt.astimezone(timezone.utc)


def detect_serial_location_conflict(events):
    """
    Detect same serial observed at different locations
    within a short time window.

    This is only a triage signal. It does not prove
    geographic impossibility or counterfeiting.
    """

    findings = []

    serial_events = {}

    for event in events:
        serial = event.get("serial_number")

        if not serial:
            continue

        serial_events.setdefault(serial, []).append(event)

    for serial, records in serial_events.items():

        records.sort(
            key=lambda e: parse_time(e["event_time_utc"])
        )

        for index in range(len(records) - 1):

            first = records[index]
            second = records[index + 1]

            first_time = parse_time(
                first["event_time_utc"]
            )

            second_time = parse_time(
                second["event_time_utc"]
            )

            minutes = (
                second_time - first_time
            ).total_seconds() / 60

            first_location = first.get("location")
            second_location = second.get("location")

            if (
                first_location
                and second_location
                and first_location != second_location
                and 0 <= minutes <= 30
            ):
                findings.append({
                    "rule_id": "R-001",
                    "reason_code": "SERIAL_LOCATION_CONFLICT",
                    "serial_number": serial,
                    "description": (
                        "Same serial observed at different "
                        "locations within 30 minutes"
                    ),
                    "evidence_refs": [
                        first.get("event_id"),
                        second.get("event_id")
                    ]
                })

    return findings


def detect_duplicate_commissioning(events):

    findings = []
    seen = {}

    for event in events:

        if event.get("biz_step") != "COMMISSIONING":
            continue

        serial = event.get("serial_number")

        if not serial:
            continue

        if serial in seen:

            findings.append({
                "rule_id": "R-002",
                "reason_code": "DUPLICATE_COMMISSIONING",
                "serial_number": serial,
                "description": (
                    "Serial has multiple commissioning events"
                ),
                "evidence_refs": [
                    seen[serial].get("event_id"),
                    event.get("event_id")
                ]
            })

        else:
            seen[serial] = event

    return findings


def detect_status_conflicts(identity_result):

    findings = []

    reason_codes = identity_result.get(
        "reason_codes", []
    )

    if "PRODUCT_NOT_ACTIVE" in reason_codes:

        findings.append({
            "rule_id": "R-002",
            "reason_code": "SERIAL_STATUS_CONFLICT",
            "description": (
                "Product master indicates a non-active status"
            ),
            "evidence_refs": []
        })

    return findings


def detect_missing_milestones(trace_result):

    findings = []

    missing = trace_result.get(
        "missing_steps", []
    )

    for step in missing:

        findings.append({
            "rule_id": "R-005",
            "reason_code": "MISSING_CRITICAL_MILESTONE",
            "description": f"Missing milestone: {step}",
            "evidence_refs": trace_result.get(
                "evidence_refs", []
            )
        })

    return findings


def detect_aggregation_mismatch(aggregation_checks):

    findings = []

    for check in aggregation_checks:

        if not check.get("is_valid", True):

            findings.append({
                "rule_id": "R-003",
                "reason_code": "AGGREGATION_MISMATCH",
                "description": check.get(
                    "description",
                    "Unexpected parent-child relationship"
                ),
                "evidence_refs": check.get(
                    "evidence_refs", []
                )
            })

    return findings


def detect_route_deviation(route_checks):

    findings = []

    for check in route_checks:

        if check.get("deviated") is True:

            findings.append({
                "rule_id": "R-004",
                "reason_code": "ROUTE_DEVIATION",
                "description": check.get(
                    "description",
                    "Actual route differs from approved route"
                ),
                "evidence_refs": check.get(
                    "evidence_refs", []
                )
            })

    return findings


def detect_partner_source_mismatch(events):

    findings = []

    for event in events:

        if event.get("source_verified") is False:

            findings.append({
                "rule_id": "R-007",
                "reason_code": "PARTNER_SOURCE_MISMATCH",
                "description": (
                    "Partner message source verification failed"
                ),
                "evidence_refs": [
                    event.get("event_id")
                ]
            })

    return findings


def calculate_risk_score(findings):

    total = 0

    for finding in findings:

        code = finding["reason_code"]

        total += RISK_WEIGHTS.get(code, 0)

    # MVP score cap
    return min(total, 100)


def analyze_counterfeit_risk(
    identity_result,
    trace_result,
    events,
    aggregation_checks=None,
    route_checks=None
):

    aggregation_checks = aggregation_checks or []
    route_checks = route_checks or []

    findings = []

    findings.extend(
        detect_serial_location_conflict(events)
    )

    findings.extend(
        detect_duplicate_commissioning(events)
    )

    findings.extend(
        detect_status_conflicts(identity_result)
    )

    findings.extend(
        detect_missing_milestones(trace_result)
    )

    findings.extend(
        detect_aggregation_mismatch(
            aggregation_checks
        )
    )

    findings.extend(
        detect_route_deviation(route_checks)
    )

    findings.extend(
        detect_partner_source_mismatch(events)
    )

    risk_score = calculate_risk_score(findings)

    if risk_score >= 60:
        risk_level = "HIGH"

    elif risk_score >= 30:
        risk_level = "MEDIUM"

    else:
        risk_level = "LOW"

    evidence_refs = []

    for finding in findings:
        evidence_refs.extend(
            ref for ref in finding.get("evidence_refs", [])
            if ref
        )

    evidence_refs = list(set(evidence_refs))

    return {
        "status": "RISK_ASSESSED",
        "risk_score": risk_score,
        "risk_level": risk_level,
        "findings": findings,
        "reason_codes": list({
            finding["reason_code"]
            for finding in findings
        }),
        "evidence_refs": evidence_refs,
        "missing_data": [],
        "confidence": None,
        "decision": "HUMAN_REVIEW_REQUIRED",
        "model_version": "rules-mvp-v1"
    }

# ==========================================
# A04 - AGENT REGISTRY INTEGRATION
# ==========================================

from backend.domain.schemas.agent_contract import (
    AgentOutput,
    AgentFinding,
)


def _extract_agent_details(result):

    if not isinstance(result, dict):
        return {}

    details = result.get("details", {})

    if isinstance(details, dict):
        nested = details.get("identity_result")

        if isinstance(nested, dict):
            return nested

        return {
            **details,
            **{
                key: value
                for key, value in result.items()
                if key != "details"
            },
        }

    return result


def _normalize_counterfeit_events(
    events,
    serial_number,
):

    normalized = []

    for event in events:

        if not isinstance(event, dict):
            continue

        epc_list = event.get(
            "epc_list",
            event.get("epcList", []),
        )

        if isinstance(epc_list, str):
            epc_list = [epc_list]

        # Include only events related to the target serial.
        matching = (
            serial_number in epc_list
            or any(
                isinstance(epc, str)
                and epc.endswith("." + serial_number)
                for epc in epc_list
            )
        )

        if not matching:
            continue

        event_time = (
            event.get("event_time_utc")
            or event.get("eventTime")
        )

        if not event_time:
            continue

        location = event.get("location")

        if not location:
            location = event.get("biz_location")

        if not location:
            location = event.get("bizLocation")

        normalized.append({
            "event_id": event.get("event_id")
                or event.get("eventID"),
            "serial_number": serial_number,
            "event_time_utc": event_time,
            "biz_step": (
                event.get("biz_step")
                or event.get("bizStep", "")
            ).upper().split(":")[-1].split("/")[-1],
            "location": location,
            "source_verified": event.get(
                "source_verified"
            ),
        })

    return normalized


def run(payload: dict) -> dict:
    """
    A04 - Counterfeit Intelligence Agent.

    Receives AgentInput dictionary from AgentRegistry
    and returns AgentOutput-compatible data.
    """

    if not isinstance(payload, dict):
        raise ValueError("A04 payload must be a dictionary")

    context = payload.get("context", {})

    if not isinstance(context, dict):
        context = {}

    identity_result = _extract_agent_details(
        context.get("identity_result", {})
    )

    trace_output = context.get(
        "trace_result", {}
    )

    trace_details = _extract_agent_details(
        trace_output
    )

    trace_result = trace_details.get(
        "traceability_result", {}
    )

    if not isinstance(trace_result, dict):
        trace_result = {}

    serial_number = identity_result.get(
        "serial_number"
    )

    if not serial_number:
        serial_number = context.get(
            "serial_number"
        )

    raw_events = context.get(
        "normalized_events", []
    )

    events = _normalize_counterfeit_events(
        raw_events,
        serial_number,
    ) if serial_number else []

    analysis = analyze_counterfeit_risk(
        identity_result=identity_result,
        trace_result=trace_result,
        events=events,
        aggregation_checks=context.get(
            "aggregation_checks", []
        ),
        route_checks=context.get(
            "route_checks", []
        ),
    )

    findings = []

    for index, finding in enumerate(
        analysis.get("findings", []),
        start=1,
    ):

        findings.append(
            AgentFinding(
                finding_id=f"A04-F-{index:04d}",
                category="COUNTERFEIT_RISK",
                description=finding.get(
                    "description",
                    "Counterfeit risk signal detected",
                ),
                severity="WARNING",
                source_agent="A04",
                evidence_refs=[
                    ref
                    for ref in finding.get(
                        "evidence_refs", []
                    )
                    if ref
                ],
                reason_code=finding.get(
                    "reason_code"
                ),
                uncertainty=(
                    "Risk signal only. "
                    "Not proof of counterfeiting."
                ),
            )
        )

    return AgentOutput(
        status="COMPLETED",
        findings=findings,
        evidence_refs=analysis.get(
            "evidence_refs", []
        ),
        missing_data=analysis.get(
            "missing_data", []
        ),
        confidence=None,
        reason_codes=analysis.get(
            "reason_codes", []
        ),
        model_version=analysis.get(
            "model_version", "rules-mvp-v1"
        ),
        details={
            "agent": "A04_COUNTERFEIT_INTELLIGENCE",
            "risk_score": analysis.get("risk_score"),
            "risk_level": analysis.get("risk_level"),
            "decision": analysis.get("decision"),
            "risk_assessment": analysis,
            "events_analyzed": len(events),
        },
    ).model_dump()