"""Small helpers shared by several routers."""

from uuid import UUID

from fastapi import HTTPException, status

from app.auth.models import User
from app.auth.policy import can_view_order
from app.models import PurchaseOrder
from app.repositories.orders import OrderRepository


def get_order_or_404(
    repo: OrderRepository, user: User, order_id: UUID, *, fresh: bool = False
) -> PurchaseOrder:
    order = repo.get(order_id, fresh=fresh)
    # Someone else's order gets the SAME 404 as a missing one. A 403 would confirm that the
    # order exists, which is information the caller has no right to.
    if order is None or not can_view_order(user, order):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return order
