import pytest
from pydantic import ValidationError

from app.models import InvalidTransitionError, OrderLine, OrderStatus, PurchaseOrder


def make_order() -> PurchaseOrder:
    return PurchaseOrder(
        supplier_id=7,
        lines=[
            OrderLine(part_number="BATT-500", quantity=500),
            OrderLine(part_number="CELL-9", quantity=20),
        ],
    )


def test_new_order_is_draft_and_sums_quantity() -> None:
    order = make_order()
    assert order.status is OrderStatus.DRAFT
    assert order.total_quantity == 520


def test_confirm_moves_draft_to_confirmed() -> None:
    order = make_order()
    order.confirm()
    assert order.status is OrderStatus.CONFIRMED


def test_confirm_twice_raises() -> None:
    order = make_order()
    order.confirm()
    with pytest.raises(InvalidTransitionError):
        order.confirm()


def test_cancel_from_draft() -> None:
    order = make_order()
    order.cancel()
    assert order.status is OrderStatus.CANCELLED


def test_cancel_from_confirmed() -> None:
    order = make_order()
    order.confirm()
    order.cancel()
    assert order.status is OrderStatus.CANCELLED


def test_cancel_twice_raises() -> None:
    order = make_order()
    order.cancel()
    with pytest.raises(InvalidTransitionError):
        order.cancel()


def test_cannot_confirm_a_cancelled_order() -> None:
    order = make_order()
    order.cancel()
    with pytest.raises(InvalidTransitionError):
        order.confirm()


@pytest.mark.parametrize("quantity", [0, -5, 1_000_001])
def test_bad_quantity_is_rejected(quantity: int) -> None:
    with pytest.raises(ValidationError):
        OrderLine(part_number="BATT-500", quantity=quantity)


def test_bad_part_number_is_rejected() -> None:
    with pytest.raises(ValidationError):
        OrderLine(part_number="'; DROP TABLE orders;--", quantity=1)


@pytest.mark.parametrize("raw", ["batt-500", "  BATT-500  ", "Batt-500"])
def test_part_number_is_normalized(raw: str) -> None:
    assert OrderLine(part_number=raw, quantity=1).part_number == "BATT-500"


def test_non_string_part_number_still_gives_a_validation_error() -> None:
    with pytest.raises(ValidationError):
        OrderLine.model_validate({"part_number": None, "quantity": 1})


def test_order_needs_at_least_one_line() -> None:
    with pytest.raises(ValidationError):
        PurchaseOrder(supplier_id=7, lines=[])


def test_string_numbers_are_converted_from_json_like_input() -> None:
    line = OrderLine.model_validate({"part_number": "BATT-500", "quantity": "12"})
    assert line.quantity == 12


def test_line_is_immutable() -> None:
    line = OrderLine(part_number="BATT-500", quantity=1)
    with pytest.raises(ValidationError):
        line.quantity = 99
