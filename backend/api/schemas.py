
from typing import Any

from pydantic import BaseModel, Field, ConfigDict


class InvestigationCreateRequest(BaseModel):
    product_gtin: str = Field(min_length=1, max_length=14)
    serial_number: str = Field(min_length=1, max_length=100)
    shipment_id: str | None = Field(default=None, max_length=150)
    jurisdiction: str = Field(default="IN", min_length=2, max_length=10)
    description: str | None = Field(default=None, max_length=2000)

    model_config = ConfigDict(str_strip_whitespace=True)


class InvestigationRunRequest(BaseModel):
    workflow_input: dict[str, Any] = Field(default_factory=dict)


class HumanReviewRequest(BaseModel):
    decision: str = Field(min_length=1, max_length=30)
    rationale: str = Field(min_length=1, max_length=4000)

    model_config = ConfigDict(str_strip_whitespace=True)


class EPCISEventRequest(BaseModel):
    event_id: str
    event_type: str
    event_time: str
    biz_step: str | None = None
    partner_id: str | None = None
    raw_payload: dict[str, Any]
