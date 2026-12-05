from backend.agents.investigation_agent import (
    InvestigationAgent
)


investigation_agent = InvestigationAgent()


def run_investigation(
    workflow_id,
    product_data,
    identity_result,
    trace_result,
    risk_result,
    cold_chain_result,
    regulatory_result
):

    report = investigation_agent.generate_investigation_report(

        workflow_id=workflow_id,

        product_data=product_data,

        identity_result=identity_result,

        trace_result=trace_result,

        risk_result=risk_result,

        cold_chain_result=cold_chain_result,

        regulatory_result=regulatory_result
    )

    return report