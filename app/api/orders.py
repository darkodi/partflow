from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from app.api.dependencies import Audit, BuyerOrAdmin, CurrentUser, OrderRepo
from app.audit.log import AuditAction, AuditEvent, Details
from app.auth.models import User
from app.auth.policy import can_view_order, supplier_scope
from app.models import PurchaseOrder
from app.schemas.orders import CreateOrderRequest, OrderResponse

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(
    body: CreateOrderRequest, repo: OrderRepo, user: BuyerOrAdmin, audit: Audit
) -> OrderResponse:
    order = PurchaseOrder(supplier_id=body.supplier_id, lines=body.lines)
    repo.add(order)
    _record(audit, user, order, AuditAction.ORDER_CREATED, {"supplier_id": order.supplier_id})
    return OrderResponse.from_order(order)


@router.get("", response_model=list[OrderResponse])
def list_orders(
    repo: OrderRepo,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderResponse]:
    """List orders, a page at a time (never return an unbounded list).

    Suppliers get only their own company's orders: the filter is part of the query.
    """
    orders = repo.list_orders(limit=limit, offset=offset, supplier_id=supplier_scope(user))
    return [OrderResponse.from_order(o) for o in orders]


def _record(
    audit: Audit, user: User, order: PurchaseOrder, action: AuditAction, details: Details
) -> None:
    """Write the audit event AFTER the change is saved. Only ids and statuses, no personal data."""
    audit.record(
        AuditEvent(
            order_id=order.id,
            actor_id=user.id,
            actor_role=user.role,
            action=action,
            details=details,
        )
    )


def _get_or_404(
    repo: OrderRepo, user: User, order_id: UUID, *, fresh: bool = False
) -> PurchaseOrder:
    order = repo.get(order_id, fresh=fresh)
    # Someone else's order gets the SAME 404 as a missing one. A 403 would confirm that the
    # order exists, which is information the caller has no right to.
    if order is None or not can_view_order(user, order):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return order


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(order_id: UUID, repo: OrderRepo, user: CurrentUser) -> OrderResponse:
    return OrderResponse.from_order(_get_or_404(repo, user, order_id))


@router.post("/{order_id}/confirm", response_model=OrderResponse)
def confirm_order(
    order_id: UUID, repo: OrderRepo, user: BuyerOrAdmin, audit: Audit
) -> OrderResponse:
    # fresh=True: a change is decided on the real data, never on a cached copy.
    order = _get_or_404(repo, user, order_id, fresh=True)
    before = order.status
    order.confirm()  # may raise InvalidTransitionError, which becomes a 409
    repo.save(order)
    _record(audit, user, order, AuditAction.ORDER_CONFIRMED, {"from": before, "to": order.status})
    return OrderResponse.from_order(order)


@router.post("/{order_id}/cancel", response_model=OrderResponse)
def cancel_order(
    order_id: UUID, repo: OrderRepo, user: BuyerOrAdmin, audit: Audit
) -> OrderResponse:
    order = _get_or_404(repo, user, order_id, fresh=True)
    before = order.status
    order.cancel()  # may raise InvalidTransitionError, which becomes a 409
    repo.save(order)
    _record(audit, user, order, AuditAction.ORDER_CANCELLED, {"from": before, "to": order.status})
    return OrderResponse.from_order(order)
