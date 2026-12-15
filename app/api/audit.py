from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.dependencies import AdminOnly, Audit, BuyerOrAdmin
from app.schemas.audit import AuditEventResponse

router = APIRouter(tags=["audit"])

Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("/orders/{order_id}/audit", response_model=list[AuditEventResponse])
def order_history(
    order_id: UUID, audit: Audit, _: BuyerOrAdmin, limit: Limit = 100
) -> list[AuditEventResponse]:
    """Everything that happened to one order, oldest first."""
    return [AuditEventResponse.from_event(e) for e in audit.for_order(order_id, limit)]


@router.get("/audit", response_model=list[AuditEventResponse])
def actor_history(
    actor_id: UUID, audit: Audit, _: AdminOnly, limit: Limit = 100
) -> list[AuditEventResponse]:
    """Everything one user did, newest first. Admins only: it shows what a person did."""
    return [AuditEventResponse.from_event(e) for e in audit.for_actor(actor_id, limit)]
