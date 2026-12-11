from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models import OrderLine, OrderStatus, PurchaseOrder


class CreateOrderRequest(BaseModel):
    """What a client may send to create an order.

    Deliberately has no `id` or `status`: the server decides those.
    `extra="forbid"` rejects any other field instead of silently ignoring it.
    """

    model_config = ConfigDict(extra="forbid")

    supplier_id: int = Field(gt=0)
    lines: list[OrderLine] = Field(min_length=1, max_length=100)


class OrderResponse(BaseModel):
    """What the API sends back about an order."""

    id: UUID
    supplier_id: int
    lines: list[OrderLine]
    status: OrderStatus
    total_quantity: int

    @classmethod
    def from_order(cls, order: PurchaseOrder) -> "OrderResponse":
        return cls(
            id=order.id,
            supplier_id=order.supplier_id,
            lines=order.lines,
            status=order.status,
            total_quantity=order.total_quantity,
        )
