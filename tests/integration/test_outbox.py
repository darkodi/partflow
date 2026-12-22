"""The transactional outbox against a real Postgres.

record -> shipments row AND outbox row (one transaction)  ->  relay -> queue -> sent_at set.
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import OrderLine, PurchaseOrder
from app.outbox import relay_once
from app.queue.shipments import InMemoryNoticeQueue, QueueUnavailableError, ShipmentNotice
from app.repositories.postgres_orders import PostgresOrderRepository
from app.repositories.shipments import PostgresShipmentStore, TrackingNumberConflictError

pytestmark = pytest.mark.integration


class DownQueue:
    """A queue that is unreachable, like SQS during an outage."""

    def send(self, notice: ShipmentNotice) -> None:
        raise QueueUnavailableError


class FailsAfterOne:
    """Works once, then goes down: the relay must keep the first and retry the rest."""

    def __init__(self) -> None:
        self.sent: list[ShipmentNotice] = []

    def send(self, notice: ShipmentNotice) -> None:
        if self.sent:
            raise QueueUnavailableError
        self.sent.append(notice)


def make_order(session: Session, supplier_id: int) -> uuid.UUID:
    order = PurchaseOrder(supplier_id=supplier_id, lines=[OrderLine(part_number="A-1", quantity=1)])
    PostgresOrderRepository(session).add(order)
    return order.id


def notice_for(order_id: uuid.UUID, tracking_no: str) -> dict[str, str]:
    return ShipmentNotice(order_id=order_id, tracking_no=tracking_no).model_dump(mode="json")


def count(session: Session, *, sent: bool | None = None) -> int:
    """Rows in the outbox: all, only sent ones (sent=True) or only waiting ones (sent=False)."""
    query = {
        None: "SELECT count(*) FROM outbox",
        True: "SELECT count(*) FROM outbox WHERE sent_at IS NOT NULL",
        False: "SELECT count(*) FROM outbox WHERE sent_at IS NULL",
    }[sent]
    return int(session.execute(text(query)).scalar_one())


def test_a_new_shipment_also_writes_an_outbox_row_and_a_repeat_does_not(
    db_session: Session, supplier_id: int
) -> None:
    order_id = make_order(db_session, supplier_id)
    store = PostgresShipmentStore(db_session)
    store.record(order_id, "TRK-1", notice_for(order_id, "TRK-1"))
    store.record(order_id, "TRK-1", notice_for(order_id, "TRK-1"))  # a repeat
    assert count(db_session, sent=False) == 1


def test_a_rejected_notice_leaves_no_outbox_row(db_session: Session, supplier_id: int) -> None:
    first, second = make_order(db_session, supplier_id), make_order(db_session, supplier_id)
    store = PostgresShipmentStore(db_session)
    store.record(first, "TRK-1", notice_for(first, "TRK-1"))
    with pytest.raises(TrackingNumberConflictError):
        store.record(second, "TRK-1", notice_for(second, "TRK-1"))  # same number, other order
    assert count(db_session) == 1  # only the first notice's row


def test_the_relay_sends_each_message_once_and_marks_it_sent(
    db_session: Session, supplier_id: int
) -> None:
    order_id = make_order(db_session, supplier_id)
    PostgresShipmentStore(db_session).record(order_id, "TRK-1", notice_for(order_id, "TRK-1"))
    queue = InMemoryNoticeQueue()
    assert relay_once(db_session, queue) == 1
    assert queue.sent == [ShipmentNotice(order_id=order_id, tracking_no="TRK-1")]
    assert relay_once(db_session, queue) == 0  # nothing new: no second copy
    assert count(db_session, sent=True) == 1


def test_a_queue_outage_loses_nothing_and_the_next_round_delivers(
    db_session: Session, supplier_id: int
) -> None:
    order_id = make_order(db_session, supplier_id)
    PostgresShipmentStore(db_session).record(order_id, "TRK-1", notice_for(order_id, "TRK-1"))
    assert relay_once(db_session, DownQueue()) == 0
    assert count(db_session, sent=False) == 1  # still waiting, not lost
    queue = InMemoryNoticeQueue()
    assert relay_once(db_session, queue) == 1  # the queue is back
    assert len(queue.sent) == 1


def test_a_partial_outage_keeps_what_was_sent_and_retries_the_rest(
    db_session: Session, supplier_id: int
) -> None:
    store = PostgresShipmentStore(db_session)
    for tracking_no in ("TRK-1", "TRK-2", "TRK-3"):
        order_id = make_order(db_session, supplier_id)
        store.record(order_id, tracking_no, notice_for(order_id, tracking_no))
    assert relay_once(db_session, FailsAfterOne()) == 1
    assert count(db_session, sent=True) == 1
    assert count(db_session, sent=False) == 2
    queue = InMemoryNoticeQueue()
    assert relay_once(db_session, queue) == 2
    assert len(queue.sent) == 2


def test_the_relay_respects_its_batch_size(db_session: Session, supplier_id: int) -> None:
    store = PostgresShipmentStore(db_session)
    for tracking_no in ("TRK-1", "TRK-2", "TRK-3"):
        order_id = make_order(db_session, supplier_id)
        store.record(order_id, tracking_no, notice_for(order_id, tracking_no))
    assert relay_once(db_session, InMemoryNoticeQueue(), batch_size=2) == 2
    assert count(db_session, sent=False) == 1
