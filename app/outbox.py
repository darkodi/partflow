"""The outbox relay: moves waiting messages from the database to the queue.

    API --(one transaction)--> shipments row + outbox row     (Postgres)
                                          |
    relay (this file) reads unsent rows --+--> SQS --> worker

Why: "save to the database, then send to the queue" is two separate steps. If the process dies
or the queue is down in between, the shipment is saved but the message is lost. Writing the
message into the database in the same transaction removes that gap; the relay can then retry
as long as it needs to. Delivery is AT LEAST ONCE: if the relay dies after sending but before
marking the row, the message is sent again. The worker is idempotent, so that is harmless.
"""

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import OutboxRow
from app.queue.shipments import NoticeQueue, QueueUnavailableError, ShipmentNotice

logger = logging.getLogger(__name__)


def relay_once(session: Session, queue: NoticeQueue, batch_size: int = 10) -> int:
    """Send up to `batch_size` waiting messages, oldest first. Returns how many were sent.

    FOR UPDATE SKIP LOCKED: if two relays run at once, each locks different rows and skips the
    ones the other holds, so they never wait for or duplicate each other's work.
    If the queue is down we stop, keep what was sent, and leave the rest for the next round.
    """
    rows = session.scalars(
        select(OutboxRow)
        .where(OutboxRow.sent_at.is_(None))
        .order_by(OutboxRow.created_at)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    ).all()
    sent = 0
    for row in rows:
        try:
            queue.send(ShipmentNotice.model_validate(row.payload))
        except QueueUnavailableError:
            logger.warning("outbox relay: queue unavailable, will retry")
            break
        row.sent_at = func.now()
        sent += 1
    session.commit()
    return sent
