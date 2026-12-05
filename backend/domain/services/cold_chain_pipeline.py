from backend.agents.cold_chain_agent import (
    analyze_cold_chain
)

from backend.data.cold_chain_profiles import (
    COLD_CHAIN_PROFILES
)


def run_cold_chain_analysis(
    shipment_id,
    gtin,
    sensor_readings,
    shipment_data
):

    result = analyze_cold_chain(
        shipment_id=shipment_id,
        gtin=gtin,
        sensor_readings=sensor_readings,
        shipment_data=shipment_data,
        product_profiles=COLD_CHAIN_PROFILES
    )

    return {
        "cold_chain_result": result
    }