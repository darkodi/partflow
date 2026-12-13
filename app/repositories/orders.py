from typing import Protocol
from uuid import UUID

from app.models import PurchaseOrder


class UnknownSupplierError(Exception):
    """Raised when an order points at a supplier that does not exist."""


class OrderRepository(Protocol):
    """The contract every order store must follow (memory, Postgres, ...)."""

    def add(self, order: PurchaseOrder) -> None: ...

    def save(self, order: PurchaseOrder) -> None: ...

    def get(self, order_id: UUID) -> PurchaseOrder | None: ...

    def list_orders(self, limit: int, offset: int) -> list[PurchaseOrder]: ...


class InMemoryOrderRepository:
    """Keeps orders in a dict. Lost on restart: good enough until Module 3."""

    def __init__(self) -> None:
        self._orders: dict[UUID, PurchaseOrder] = {}

    def add(self, order: PurchaseOrder) -> None:
        self._orders[order.id] = order

    def save(self, order: PurchaseOrder) -> None:
        """Store changes to an existing order."""
        self._orders[order.id] = order

    def get(self, order_id: UUID) -> PurchaseOrder | None:
        return self._orders.get(order_id)

    def list_orders(self, limit: int, offset: int) -> list[PurchaseOrder]:
        # dicts remember insertion order, so this is oldest first
        return list(self._orders.values())[offset : offset + limit]
