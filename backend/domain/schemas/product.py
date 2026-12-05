from pydantic import BaseModel
from datetime import date


class ProductIdentity(BaseModel):

    gtin: str

    product_name: str

    serial_number: str

    batch_number: str

    expiry_date: date

    status: str