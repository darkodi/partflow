from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.dependencies import OrderRepo
from app.models import PurchaseOrder
from app.schemas.orders import CreateOrderRequest, OrderResponse

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(body: CreateOrderRequest, repo: OrderRepo) -> OrderResponse:
    order = PurchaseOrder(supplier_id=body.supplier_id, lines=body.lines)
    repo.add(order)
    return OrderResponse.from_order(order)


@router.get("", response_model=list[OrderResponse])
def list_orders(
    repo: OrderRepo,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderResponse]:
    """List orders, a page at a time (never return an unbounded list)."""
    return [OrderResponse.from_order(o) for o in repo.list_orders(limit=limit, offset=offset)]


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(order_id: UUID, repo: OrderRepo) -> OrderResponse:
    order = repo.get(order_id)
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return OrderResponse.from_order(order)
