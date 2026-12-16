from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import NoticeSender, OrderRepo, Shipments, SupplierOnly
from app.auth.policy import can_view_order
from app.models import OrderStatus
from app.queue.shipments import ShipmentNotice
from app.schemas.shipments import ShipmentAccepted, ShipmentNoticeRequest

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
    order = orders.get(order_id)
    # Same 404 for "missing" and "someone else's", as everywhere else.
    if order is None or not can_view_order(user, order):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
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
