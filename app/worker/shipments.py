"""The shipment worker: takes notices off the queue and settles them.

     queue --> handler(event) --> for each message: process_notice()
                                      checks the order, then marks the shipment
                                      CONFIRMED or REJECTED and writes an audit event

It is shaped like an AWS Lambda handler (module 7.5 deploys it as one), but it is plain
Python, so tests call it directly and `python -m app.cli run-worker` runs it on your laptop.

Three rules it follows:
  1. IDEMPOTENT. SQS may deliver a message twice. The second time changes nothing.
  2. A FAILURE IS AN ERROR, NOT A GUESS. If anything is wrong with the message or a store is
     down, the message is reported as failed, so SQS retries it and finally parks it in the DLQ.
  3. A BAD NOTICE IS NOT A FAILURE. "That order was cancelled meanwhile" is a normal answer:
     the shipment becomes REJECTED. Retrying could never change that.
"""

import logging
import uuid
from typing import Any

from app.audit.log import AuditAction, AuditEvent, AuditLog
from app.auth.models import Role
from app.models import OrderStatus
from app.queue.shipments import ShipmentNotice
from app.repositories.orders import OrderRepository
from app.repositories.shipments import ShipmentStore

logger = logging.getLogger(__name__)

# The "who" in the audit log for work nobody typed in. A fixed id, so one query finds it all.
SYSTEM_ACTOR_ID = uuid.UUID(int=0)


def process_notice(
    notice: ShipmentNotice, orders: OrderRepository, shipments: ShipmentStore, audit: AuditLog
) -> bool:
    """Settle one notice. True if this call did it, False if it was already settled."""
    order = orders.get(notice.order_id, fresh=True)  # decide on real data, never a cached copy
    reason: str | None = None
    if order is None:
        reason = "order_missing"
    elif order.status != OrderStatus.CONFIRMED:
        reason = f"order_{order.status.lower()}"  # e.g. the buyer cancelled after we queued it

    new_status = "REJECTED" if reason else "CONFIRMED"
    if not shipments.settle(notice.order_id, notice.tracking_no, new_status):
        return False  # a duplicate delivery: nothing to do, and no second audit event

    details: dict[str, str | int] = {"tracking_no": notice.tracking_no}
    if reason:
        details["reason"] = reason
    audit.record(
        AuditEvent(
            order_id=notice.order_id,
            actor_id=SYSTEM_ACTOR_ID,
            actor_role=Role.SYSTEM,
            action=AuditAction.SHIPMENT_REJECTED if reason else AuditAction.SHIPMENT_CONFIRMED,
            details=details,
        )
    )
    # No cache invalidation needed: the cached order holds no shipment data, so nothing it
    # contains has changed. The day an order response shows its shipments, delete the key here.
    return True


def handle_event(
    event: dict[str, Any], orders: OrderRepository, shipments: ShipmentStore, audit: AuditLog
) -> dict[str, list[dict[str, str]]]:
    """Process an SQS batch. Returns the ids of the messages that failed.

    Why report failures one by one? Lambda deletes the whole batch when the function returns
    normally. With "partial batch response" (ReportBatchItemFailures) it deletes only the
    messages we did NOT list. Without it, one bad message would make the 9 good ones repeat.
    """
    failures: list[dict[str, str]] = []
    for record in event["Records"]:
        message_id = str(record["messageId"])
        try:
            notice = ShipmentNotice.model_validate_json(record["body"])
            process_notice(notice, orders, shipments, audit)
        except Exception as exc:
            # Type and message id only: the body and exception text could hold request data.
            logger.error("Notice failed message_id=%s error=%s", message_id, type(exc).__name__)
            failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures}


def handler(event: dict[str, Any], context: object) -> dict[str, list[dict[str, str]]]:
    """The entry point AWS calls. It builds the stores, then hands over to handle_event."""
    # Imported here: only the real entry point needs the wiring code.
    from app.api.dependencies import get_audit_log
    from app.db.session import get_session_factory
    from app.repositories.postgres_orders import PostgresOrderRepository
    from app.repositories.shipments import PostgresShipmentStore

    with get_session_factory()() as session:
        return handle_event(
            event,
            PostgresOrderRepository(session),
            PostgresShipmentStore(session),
            get_audit_log(),
        )
