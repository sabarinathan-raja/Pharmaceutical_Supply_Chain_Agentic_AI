from backend.agents.counterfeit_agent import (
    analyze_counterfeit_risk
)


def run_counterfeit_analysis(
    identity_result,
    trace_result,
    events
):

    if identity_result.get("status") != "IDENTITY_RESOLVED":
        return {
            "status": "SKIPPED",
            "reason": "Product identity not resolved"
        }

    return analyze_counterfeit_risk(
        identity_result=identity_result,
        trace_result=trace_result,
        events=events
    )