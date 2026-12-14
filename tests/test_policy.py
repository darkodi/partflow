from app.auth.models import User
from app.auth.policy import can_view_order, supplier_scope
from app.models import OrderLine, PurchaseOrder


def order_for(supplier_id: int) -> PurchaseOrder:
    return PurchaseOrder(supplier_id=supplier_id, lines=[OrderLine(part_number="A-1", quantity=1)])


def test_scope_is_the_suppliers_own_company_only(people: dict[str, User]) -> None:
    assert supplier_scope(people["supplier7"]) == 7
    assert supplier_scope(people["buyer"]) is None
    assert supplier_scope(people["admin"]) is None


def test_supplier_sees_only_own_orders(people: dict[str, User]) -> None:
    assert can_view_order(people["supplier7"], order_for(7))
    assert not can_view_order(people["supplier7"], order_for(8))


def test_buyer_and_admin_see_every_order(people: dict[str, User]) -> None:
    assert can_view_order(people["buyer"], order_for(8))
    assert can_view_order(people["admin"], order_for(8))
