from pydantic import BaseModel, Field
from datetime import datetime


class EPCISEvent(BaseModel):

    event_id: str = Field(min_length=1)

    event_type: str

    gtin: str

    serial_number: str

    batch_number: str

    expiry_date: str

    event_time: datetime

    location: str