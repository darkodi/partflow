from fastapi import APIRouter, status

from app.models import PurchaseOrder
from app.schemas.orders import CreateOrderRequest, OrderResponse

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(body: CreateOrderRequest) -> OrderResponse:
    """Create a purchase order. (Not stored yet: storage arrives in session 2.3.)"""
    order = PurchaseOrder(supplier_id=body.supplier_id, lines=body.lines)
    return OrderResponse.from_order(order)
