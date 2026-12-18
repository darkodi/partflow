from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import CurrentUser, NoticeSender, OrderRepo, Shipments, SupplierOnly
from app.api.lookup import get_order_or_404
from app.models import OrderStatus
from app.queue.shipments import ShipmentNotice
from app.schemas.shipments import ShipmentAccepted, ShipmentNoticeRequest, ShipmentResponse

router = APIRouter(prefix="/orders", tags=["shipments"])


@router.post(
    "/{order_id}/shipments",
    response_model=ShipmentAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def send_shipment_notice(
    order_id: UUID,
    body: ShipmentNoticeRequest,
    orders: OrderRepo,
    shipments: Shipments,
    queue: NoticeSender,
    user: SupplierOnly,
) -> ShipmentAccepted:
    """A supplier announces a shipment. We save it as RECEIVED, queue it, and answer 202.

    The real work (confirm or reject) happens later in a worker, so this stays fast.
    """
    order = get_order_or_404(orders, user, order_id)
    if order.status != OrderStatus.CONFIRMED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Only a confirmed order can ship"
        )
    notice = ShipmentNotice(order_id=order_id, tracking_no=body.tracking_no)
    # 1. Save. A repeat of the same notice is fine: it saves nothing new.
    shipments.record(order_id, body.tracking_no, notice.model_dump(mode="json"))
    # 2. Queue. ALWAYS, even for a repeat: if the last attempt saved but failed to queue, this
    #    retry repairs it. The worker is idempotent, so a double message is harmless.
    queue.send(notice)
    return ShipmentAccepted(order_id=order_id, tracking_no=body.tracking_no)


@router.get("/{order_id}/shipments")
def list_shipments(
    order_id: UUID, orders: OrderRepo, shipments: Shipments, user: CurrentUser
) -> list[ShipmentResponse]:
    """The shipments of an order, oldest first. Same visibility rule as the order itself:
    whoever may see the order may see its shipments; anyone else gets the same 404."""
    get_order_or_404(orders, user, order_id)
    return [
        ShipmentResponse(tracking_no=s.tracking_no, status=s.status, created_at=s.created_at)
        for s in shipments.list_for_order(order_id)
    ]
