from uuid import uuid4

from app.models import OrderLine, PurchaseOrder
from app.repositories.orders import InMemoryOrderRepository


def make_order() -> PurchaseOrder:
    return PurchaseOrder(supplier_id=1, lines=[OrderLine(part_number="A-1", quantity=1)])


def test_add_then_get() -> None:
    repo = InMemoryOrderRepository()
    order = make_order()
    repo.add(order)
    assert repo.get(order.id) == order


def test_get_unknown_returns_none() -> None:
    assert InMemoryOrderRepository().get(uuid4()) is None


def test_list_respects_limit_and_offset() -> None:
    repo = InMemoryOrderRepository()
    orders = [make_order() for _ in range(5)]
    for order in orders:
        repo.add(order)
    assert repo.list_orders(limit=2, offset=1) == orders[1:3]
    assert repo.list_orders(limit=10, offset=4) == orders[4:]
    assert repo.list_orders(limit=10, offset=99) == []
