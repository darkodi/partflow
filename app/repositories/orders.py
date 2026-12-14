from typing import Protocol
from uuid import UUID

from app.models import PurchaseOrder


class UnknownSupplierError(Exception):
    """Raised when an order points at a supplier that does not exist."""


class OrderRepository(Protocol):
    """The contract every order store must follow (memory, Postgres, ...)."""

    def add(self, order: PurchaseOrder) -> None: ...

    def save(self, order: PurchaseOrder) -> None: ...

    def get(self, order_id: UUID, *, fresh: bool = False) -> PurchaseOrder | None:
        """`fresh=True` means: skip any cache and read the source of truth."""
        ...

    def list_orders(
        self, limit: int, offset: int, supplier_id: int | None = None
    ) -> list[PurchaseOrder]: ...


class InMemoryOrderRepository:
    """Keeps orders in a dict. Lost on restart: good enough until Module 3."""

    def __init__(self) -> None:
        self._orders: dict[UUID, PurchaseOrder] = {}

    def add(self, order: PurchaseOrder) -> None:
        self._orders[order.id] = order

    def save(self, order: PurchaseOrder) -> None:
        """Store changes to an existing order."""
        self._orders[order.id] = order

    def get(self, order_id: UUID, *, fresh: bool = False) -> PurchaseOrder | None:
        return self._orders.get(order_id)

    def list_orders(
        self, limit: int, offset: int, supplier_id: int | None = None
    ) -> list[PurchaseOrder]:
        # dicts remember insertion order, so this is oldest first.
        # Filter BEFORE paging, so offset and limit count only the rows the caller may see.
        orders = [o for o in self._orders.values() if supplier_id in (None, o.supplier_id)]
        return orders[offset : offset + limit]
