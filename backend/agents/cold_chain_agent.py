from datetime import datetime, timezone


def parse_timestamp(value):

    dt = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if dt.tzinfo is None:
        raise ValueError("Timezone information is required")

    return dt.astimezone(timezone.utc)


def analyze_cold_chain(
    shipment_id,
    gtin,
    sensor_readings,
    shipment_data,
    product_profiles
):

    findings = []
    data_quality_flags = []
    evidence_refs = []

    # 1. Get approved product profile
    profile = product_profiles.get(gtin)

    if not profile or not profile.get("approved"):
        return {
            "status": "PROFILE_UNAVAILABLE",
            "shipment_id": shipment_id,
            "findings": [],
            "data_quality_flags": [
                "APPROVED_PRODUCT_PROFILE_MISSING"
            ]
        }

    min_temp = profile["min_temperature"]
    max_temp = profile["max_temperature"]

    # 2. Validate shipment
    if shipment_data.get("shipment_id") != shipment_id:
        return {
            "status": "SHIPMENT_MISMATCH",
            "findings": [],
            "data_quality_flags": [
                "SHIPMENT_ID_MISMATCH"
            ]
        }

    # 3. Check shipment-product relationship
    if shipment_data.get("gtin") != gtin:
        return {
            "status": "PRODUCT_SHIPMENT_MISMATCH",
            "findings": [],
            "data_quality_flags": [
                "PRODUCT_SHIPMENT_MISMATCH"
            ]
        }

    relevant_readings = []

    # 4. Filter sensor readings
    for reading in sensor_readings:

        if reading.get("shipment_id") != shipment_id:
            continue

        if reading.get("gtin") != gtin:
            continue

        relevant_readings.append(reading)

    if not relevant_readings:
        return {
            "status": "NO_SENSOR_DATA",
            "shipment_id": shipment_id,
            "findings": [],
            "data_quality_flags": [
                "SENSOR_DATA_MISSING"
            ]
        }

    # 5. Process readings
    valid_readings = []

    for reading in relevant_readings:

        event_id = reading.get("observation_id")

        try:
            timestamp = parse_timestamp(
                reading["timestamp"]
            )
        except (ValueError, TypeError, KeyError):
            data_quality_flags.append(
                "INVALID_SENSOR_TIMESTAMP"
            )
            continue

        if reading.get("calibration_valid") is not True:
            data_quality_flags.append(
                "SENSOR_CALIBRATION_INVALID"
            )
            continue

        if reading.get("device_verified") is not True:
            data_quality_flags.append(
                "UNKNOWN_SENSOR_DEVICE"
            )
            continue

        if reading.get("temperature_unit") != "C":
            data_quality_flags.append(
                "UNSUPPORTED_TEMPERATURE_UNIT"
            )
            continue

        temperature = reading.get("temperature")

        if not isinstance(temperature, (int, float)):
            data_quality_flags.append(
                "INVALID_TEMPERATURE_VALUE"
            )
            continue

        valid_readings.append({
            "timestamp": timestamp,
            "temperature": float(temperature),
            "observation_id": event_id,
            "humidity": reading.get("humidity"),
            "latitude": reading.get("latitude"),
            "longitude": reading.get("longitude")
        })

    # 6. Sort readings
    valid_readings.sort(
        key=lambda item: item["timestamp"]
    )

    if not valid_readings:
        return {
            "status": "NO_VALID_SENSOR_DATA",
            "shipment_id": shipment_id,
            "findings": [],
            "data_quality_flags": list(
                set(data_quality_flags)
            )
        }

    # 7. Detect temperature excursions
    for reading in valid_readings:

        temperature = reading["temperature"]

        if temperature < min_temp or temperature > max_temp:

            findings.append({
                "reason_code": "TEMPERATURE_EXCURSION",
                "description": (
                    f"Temperature {temperature}°C "
                    f"outside approved profile "
                    f"({min_temp}°C to {max_temp}°C)"
                ),
                "observed_temperature": temperature,
                "observation_id": reading["observation_id"]
            })

        if reading["observation_id"]:
            evidence_refs.append(
                reading["observation_id"]
            )

    # 8. Detect missing sensor intervals
    for index in range(1, len(valid_readings)):

        previous = valid_readings[index - 1]
        current = valid_readings[index]

        gap_minutes = (
            current["timestamp"] - previous["timestamp"]
        ).total_seconds() / 60

        # Illustrative monitoring interval.
        if gap_minutes > 15:

            data_quality_flags.append(
                "SENSOR_DATA_GAP"
            )

    # 9. Final result
    return {
        "status": (
            "EXCURSION_DETECTED"
            if findings
            else "NO_EXCURSION_DETECTED"
        ),

        "shipment_id": shipment_id,
        "gtin": gtin,

        "profile_version": profile["profile_version"],

        "temperature_range": {
            "minimum": min_temp,
            "maximum": max_temp
        },

        "readings_processed": len(valid_readings),

        "findings": findings,

        "data_quality_flags": list(
            set(data_quality_flags)
        ),

        "evidence_refs": evidence_refs,

        "decision": "HUMAN_REVIEW_REQUIRED"
        if findings or data_quality_flags
        else "NO_EXCEPTION_SIGNAL"
    }


# ==========================================
# A05 - AGENT REGISTRY INTEGRATION
# ==========================================

from backend.domain.schemas.agent_contract import (
    AgentOutput,
    AgentFinding,
)


def run(payload: dict) -> dict:
    """
    A05 - Cold Chain and Logistics Agent.

    Receives AgentInput dictionary from AgentRegistry.
    Returns AgentOutput-compatible dictionary.
    """

    if not isinstance(payload, dict):
        raise ValueError("A05 payload must be a dictionary")

    context = payload.get("context", {})

    if not isinstance(context, dict):
        context = {}

    shipment_id = context.get("shipment_id")

    shipment_data = context.get(
        "shipment_data", {}
    ) or {}

    sensor_readings = context.get(
        "sensor_readings", []
    ) or []

    product_data = context.get(
        "product_data", {}
    ) or {}

    gtin = (
        context.get("product_gtin")
        or product_data.get("gtin")
    )

    product_profiles = context.get(
        "product_profiles", {}
    ) or {}

    if not isinstance(product_profiles, dict):
        product_profiles = {}

    # Support a single explicitly supplied approved profile.
    single_profile = context.get("product_profile")

    if isinstance(single_profile, dict) and gtin:
        product_profiles = {
            **product_profiles,
            gtin: single_profile,
        }

    if not isinstance(shipment_data, dict):
        shipment_data = {}

    if not isinstance(sensor_readings, list):
        sensor_readings = []

    # Run deterministic cold-chain analysis.
    assessment = analyze_cold_chain(
        shipment_id=shipment_id,
        gtin=gtin,
        sensor_readings=sensor_readings,
        shipment_data=shipment_data,
        product_profiles=product_profiles,
    )

    findings = []

    for index, item in enumerate(
        assessment.get("findings", []),
        start=1,
    ):

        findings.append(
            AgentFinding(
                finding_id=f"A05-F-{index:04d}",
                category="COLD_CHAIN",
                description=item.get(
                    "description",
                    "Cold-chain exception detected",
                ),
                severity="WARNING",
                source_agent="A05",
                evidence_refs=[
                    item["observation_id"]
                ] if item.get("observation_id") else [],
                reason_code=item.get(
                    "reason_code",
                    "TEMPERATURE_EXCURSION",
                ),
                uncertainty=(
                    "Requires assessment against the approved "
                    "product profile and shipment evidence."
                ),
            )
        )

    # Data quality flags are kept separate from
    # confirmed temperature excursion findings.
    data_quality_flags = assessment.get(
        "data_quality_flags", []
    )

    for index, flag in enumerate(
        data_quality_flags,
        start=1,
    ):

        findings.append(
            AgentFinding(
                finding_id=f"A05-DQ-{index:04d}",
                category="DATA_QUALITY",
                description=str(flag),
                severity="WARNING",
                source_agent="A05",
                reason_code=str(flag),
                uncertainty=(
                    "Data quality issue; temperature "
                    "condition cannot be fully assessed."
                ),
            )
        )

    evidence_refs = list(
        dict.fromkeys(
            ref
            for ref in assessment.get(
                "evidence_refs", []
            )
            if ref
        )
    )

    # COMPLETED means the agent executed.
    # The actual assessment status is preserved in details.
    return AgentOutput(
        status="COMPLETED",
        findings=findings,
        evidence_refs=evidence_refs,
        missing_data=list(data_quality_flags),
        confidence=None,
        reason_codes=list(dict.fromkeys(
            [
                item.get("reason_code")
                for item in assessment.get("findings", [])
                if item.get("reason_code")
            ] + list(data_quality_flags)
        )),
        model_version="deterministic-cold-chain-v1",
        details={
            "agent": "A05_COLD_CHAIN",
            "assessment": assessment,
            "assessment_status": assessment.get("status"),
            "decision": assessment.get("decision"),
            "shipment_id": shipment_id,
            "gtin": gtin,
        },
    ).model_dump()
