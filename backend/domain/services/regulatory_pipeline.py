from datetime import date

from backend.agents.regulatory_agent import (
    RegulatoryEvidenceAgent
)


regulatory_agent = RegulatoryEvidenceAgent()


def run_regulatory_analysis(
    cold_chain_result,
    jurisdiction,
    product_gtin
):

    findings = cold_chain_result.get("findings", [])

    if not findings:
        query = "Approved product storage and handling requirements"
    else:
        query = (
            "Temperature excursion handling, "
            "investigation and required quality evidence"
        )

    result = regulatory_agent.run(
        query=query,
        jurisdiction=jurisdiction,
        product_gtin=product_gtin,
        as_of_date=date.today()
    )

    return {
        "cold_chain_findings": findings,
        "regulatory_evidence": result
    }