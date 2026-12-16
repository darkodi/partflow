"""The shipment worker: confirm, reject, repeat deliveries, and failures."""

import json
import uuid

import pytest

from app.audit.log import AuditAction, InMemoryAuditLog
from app.auth.models import Role
from app.models import OrderLine, PurchaseOrder
from app.queue.shipments import ShipmentNotice
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.shipments import InMemoryShipmentStore, ShipmentNotFoundError
from app.worker.shipments import SYSTEM_ACTOR_ID, handle_event, process_notice


class Setup:
    def __init__(self) -> None:
        self.orders = InMemoryOrderRepository()
        self.shipments = InMemoryShipmentStore()
        self.audit = InMemoryAuditLog()

    def order(self, *, confirmed: bool = True) -> PurchaseOrder:
        order = PurchaseOrder(supplier_id=7, lines=[OrderLine(part_number="A-1", quantity=1)])
        self.orders.add(order)
        if confirmed:
            order.confirm()
            self.orders.save(order)
        return order

    def received(self, order: PurchaseOrder, tracking_no: str = "TRK-1") -> ShipmentNotice:
        """What the API did: save as RECEIVED."""
        notice = ShipmentNotice(order_id=order.id, tracking_no=tracking_no)
        self.shipments.record(order.id, tracking_no, {})
        return notice

    def process(self, notice: ShipmentNotice) -> bool:
        return process_notice(notice, self.orders, self.shipments, self.audit)


@pytest.fixture
def s() -> Setup:
    return Setup()


def test_a_notice_for_a_confirmed_order_is_confirmed_and_audited(s: Setup) -> None:
    notice = s.received(s.order())
    assert s.process(notice) is True
    assert s.shipments.status_by_tracking["TRK-1"] == "CONFIRMED"
    [event] = s.audit.for_order(notice.order_id)
    assert event.action == AuditAction.SHIPMENT_CONFIRMED
    assert (event.actor_id, event.actor_role) == (SYSTEM_ACTOR_ID, Role.SYSTEM)
    assert event.details == {"tracking_no": "TRK-1"}


def test_delivering_the_same_message_twice_changes_nothing_the_second_time(s: Setup) -> None:
    notice = s.received(s.order())
    assert s.process(notice) is True
    assert s.process(notice) is False
    assert len(s.audit.for_order(notice.order_id)) == 1  # one event, not two


def test_a_cancelled_order_rejects_the_shipment_instead_of_failing(s: Setup) -> None:
    order = s.order()
    notice = s.received(order)
    order.cancel()  # the buyer cancelled after the notice was queued
    s.orders.save(order)
    assert s.process(notice) is True
    assert s.shipments.status_by_tracking["TRK-1"] == "REJECTED"
    [event] = s.audit.for_order(order.id)
    assert event.action == AuditAction.SHIPMENT_REJECTED
    assert event.details == {"tracking_no": "TRK-1", "reason": "order_cancelled"}


def test_a_notice_without_a_saved_shipment_is_an_error(s: Setup) -> None:
    notice = ShipmentNotice(order_id=s.order().id, tracking_no="NOPE")
    with pytest.raises(ShipmentNotFoundError):
        s.process(notice)


def record(message_id: str, body: str) -> dict[str, str]:
    return {"messageId": message_id, "body": body}


def test_a_batch_reports_only_the_failed_messages(s: Setup) -> None:
    good = s.received(s.order(), "TRK-GOOD")
    missing = ShipmentNotice(order_id=s.order().id, tracking_no="TRK-LOST")
    event = {
        "Records": [
            record("m1", good.model_dump_json()),
            record("m2", "this is not json"),  # poison: can never succeed
            record("m3", missing.model_dump_json()),
            record("m4", json.dumps({"order_id": str(uuid.uuid4()), "extra": 1})),
        ]
    }
    result = handle_event(event, s.orders, s.shipments, s.audit)
    assert result == {
        "batchItemFailures": [
            {"itemIdentifier": "m2"},
            {"itemIdentifier": "m3"},
            {"itemIdentifier": "m4"},
        ]
    }
    assert s.shipments.status_by_tracking["TRK-GOOD"] == "CONFIRMED"  # m1 was not harmed


def test_failure_logs_hold_no_message_body(s: Setup, caplog: pytest.LogCaptureFixture) -> None:
    secret_body = "ann@example.com is not json"
    handle_event({"Records": [record("m1", secret_body)]}, s.orders, s.shipments, s.audit)
    assert "m1" in caplog.text
    assert "ann@example.com" not in caplog.text
