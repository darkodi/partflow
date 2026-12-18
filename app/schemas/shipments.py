import datetime as dt
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ShipmentNoticeRequest(BaseModel):
    """What a supplier sends. The order id is in the URL, so it can't disagree with the body."""

    model_config = ConfigDict(extra="forbid")

    tracking_no: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


class ShipmentAccepted(BaseModel):
    """202 Accepted: "we have it and will process it", not "it is processed"."""

    order_id: UUID
    tracking_no: str
    status: str = "RECEIVED"


class ShipmentResponse(BaseModel):
    """One shipment of an order, as shown to someone allowed to see that order."""

    tracking_no: str
    status: str
    created_at: dt.datetime
