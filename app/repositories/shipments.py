"""Recording shipment notices, safely, even when the same notice arrives twice."""

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import OutboxRow, ShipmentRow


class ShipmentNotFoundError(Exception):
    """A queued notice has no saved shipment. Should be impossible: we save before we queue."""


class TrackingNumberConflictError(Exception):
    """The tracking number is already used by a shipment of a DIFFERENT order."""


@dataclass(frozen=True)
class ShipmentSummary:
    """What we show about a shipment. The raw notice stays inside: callers don't need it."""

    tracking_no: str
    status: str
    created_at: dt.datetime


def record_shipment(
    session: Session, order_id: uuid.UUID, tracking_no: str, raw_notice: dict[str, Any]
) -> bool:
    """Save a shipment notice. Returns True if it is new, False if it was already recorded.

    A new notice also gets an outbox row (same transaction); the relay sends it to the queue.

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
    if created:
        # Transactional outbox: the note "send this to the queue" is saved in the SAME
        # transaction as the shipment (one commit below). Either both exist or neither does,
        # so a crash can never leave a saved shipment that nobody will ever queue.
        session.add(OutboxRow(id=uuid.uuid4(), payload=raw_notice))
    else:
        # Already there. Same order = a harmless repeat. Other order = a real problem.
        existing_order = session.scalar(
            select(ShipmentRow.order_id).where(ShipmentRow.tracking_no == tracking_no)
        )
        if existing_order != order_id:
            session.rollback()
            raise TrackingNumberConflictError
    session.commit()
    return created


class ShipmentStore(Protocol):
    """What the endpoint needs: record a notice, safely repeatable. Two implementations."""

    def record(self, order_id: uuid.UUID, tracking_no: str, raw_notice: dict[str, Any]) -> bool:
        """True if the notice is new, False if the same notice was already recorded."""
        ...

    def settle(self, order_id: uuid.UUID, tracking_no: str, new_status: str) -> bool:
        """Move RECEIVED to CONFIRMED or REJECTED. True only for the call that did it.

        A shipment that is already settled returns False, which makes the worker idempotent.
        Raises ShipmentNotFoundError if no such shipment exists.
        """
        ...

    def list_for_order(self, order_id: uuid.UUID) -> list[ShipmentSummary]:
        """The shipments of one order, oldest first."""
        ...


class InMemoryShipmentStore:
    def __init__(self) -> None:
        self._order_by_tracking: dict[str, uuid.UUID] = {}
        self.status_by_tracking: dict[str, str] = {}
        self._created_at: dict[str, dt.datetime] = {}

    def record(self, order_id: uuid.UUID, tracking_no: str, raw_notice: dict[str, Any]) -> bool:
        existing = self._order_by_tracking.get(tracking_no)
        if existing is None:
            self._order_by_tracking[tracking_no] = order_id
            self.status_by_tracking[tracking_no] = "RECEIVED"
            self._created_at[tracking_no] = dt.datetime.now(dt.UTC)
            return True
        if existing != order_id:
            raise TrackingNumberConflictError
        return False

    def settle(self, order_id: uuid.UUID, tracking_no: str, new_status: str) -> bool:
        if self._order_by_tracking.get(tracking_no) != order_id:
            raise ShipmentNotFoundError
        if self.status_by_tracking[tracking_no] != "RECEIVED":
            return False
        self.status_by_tracking[tracking_no] = new_status
        return True

    def list_for_order(self, order_id: uuid.UUID) -> list[ShipmentSummary]:
        return [
            ShipmentSummary(tracking_no, self.status_by_tracking[tracking_no], created)
            for tracking_no, created in self._created_at.items()
            if self._order_by_tracking[tracking_no] == order_id
        ]


class PostgresShipmentStore:
    def __init__(self, session: Session) -> None:
        self._session = session

    def record(self, order_id: uuid.UUID, tracking_no: str, raw_notice: dict[str, Any]) -> bool:
        return record_shipment(self._session, order_id, tracking_no, raw_notice)

    def settle(self, order_id: uuid.UUID, tracking_no: str, new_status: str) -> bool:
        # One atomic statement: "change it, but only if it is still RECEIVED". Two workers
        # racing on the same notice: the database lets exactly one of them win.
        stmt = (
            update(ShipmentRow)
            .where(
                ShipmentRow.tracking_no == tracking_no,
                ShipmentRow.order_id == order_id,
                ShipmentRow.status == "RECEIVED",
            )
            .values(status=new_status)
            .returning(ShipmentRow.id)
        )
        changed = self._session.execute(stmt).scalar_one_or_none() is not None
        if not changed:
            exists = self._session.scalar(
                select(ShipmentRow.id).where(
                    ShipmentRow.tracking_no == tracking_no, ShipmentRow.order_id == order_id
                )
            )
            self._session.rollback()
            if exists is None:
                raise ShipmentNotFoundError
            return False
        self._session.commit()
        return True

    def list_for_order(self, order_id: uuid.UUID) -> list[ShipmentSummary]:
        rows = self._session.execute(
            select(ShipmentRow.tracking_no, ShipmentRow.status, ShipmentRow.created_at)
            .where(ShipmentRow.order_id == order_id)
            .order_by(ShipmentRow.created_at, ShipmentRow.tracking_no)
        )
        return [ShipmentSummary(r.tracking_no, r.status, r.created_at) for r in rows]
