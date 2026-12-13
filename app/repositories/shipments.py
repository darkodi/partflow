"""Recording shipment notices, safely, even when the same notice arrives twice."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import ShipmentRow


class TrackingNumberConflictError(Exception):
    """The tracking number is already used by a shipment of a DIFFERENT order."""


def record_shipment(
    session: Session, order_id: uuid.UUID, tracking_no: str, raw_notice: dict[str, Any]
) -> bool:
    """Save a shipment notice. Returns True if it is new, False if it was already recorded.

    Safe to call twice with the same notice (retries, double clicks, SQS delivering a message
    twice): the second call changes nothing. This is "idempotent".

    Why not "SELECT first, INSERT if missing"? Two requests can both SELECT, both see nothing,
    and both INSERT (a race). ON CONFLICT DO NOTHING lets the database decide atomically.
    """
    stmt = (
        insert(ShipmentRow)
        .values(id=uuid.uuid4(), order_id=order_id, tracking_no=tracking_no, raw_notice=raw_notice)
        .on_conflict_do_nothing(index_elements=["tracking_no"])
        .returning(ShipmentRow.id)
    )
    created = session.execute(stmt).scalar_one_or_none() is not None
    if not created:
        # Already there. Same order = a harmless repeat. Other order = a real problem.
        existing_order = session.scalar(
            select(ShipmentRow.order_id).where(ShipmentRow.tracking_no == tracking_no)
        )
        if existing_order != order_id:
            session.rollback()
            raise TrackingNumberConflictError
    session.commit()
    return created
