
from typing import Any
from pydantic import BaseModel, Field


class AgentFinding(BaseModel):

    finding_id: str

    category: str

    description: str

    severity: str = "INFO"

    source_agent: str

    evidence_refs: list[str] = Field(default_factory=list)

    reason_code: str | None = None

    uncertainty: str | None = None


class AgentInput(BaseModel):

    workflow_id: str

    case_id: str

    tenant_id: str = "DEFAULT"

    jurisdiction: str = "IN"

    product_scope: list[str] = Field(default_factory=list)

    evidence_refs: list[str] = Field(default_factory=list)

    policy_version: str = "v1"

    context: dict[str, Any] = Field(default_factory=dict)


class AgentOutput(BaseModel):

    status: str

    findings: list[AgentFinding] = Field(default_factory=list)

    evidence_refs: list[str] = Field(default_factory=list)

    missing_data: list[str] = Field(default_factory=list)

    confidence: float | None = None

    reason_codes: list[str] = Field(default_factory=list)

    tool_trace_ids: list[str] = Field(default_factory=list)

    model_version: str = "deterministic"

    prompt_version: str = "not_applicable"

    details: dict[str, Any] = Field(default_factory=dict)
