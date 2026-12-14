"""Cache-aside for single orders: wraps any OrderRepository.

Read:  look in the cache; on a miss read the database and remember the answer for a while.
Write: change the database first, THEN throw the cached copy away.

Only the order itself is cached. Who may see it is decided by the endpoint on every request
(can_view_order), so a cache hit can never leak one company's order to another.
"""

import logging
from uuid import UUID

from pydantic import ValidationError

from app.cache import Cache
from app.models import PurchaseOrder
from app.repositories.orders import OrderRepository

logger = logging.getLogger(__name__)


def _key(order_id: UUID) -> str:
    return f"partflow:order:{order_id}"


class CachedOrderRepository:
    def __init__(self, inner: OrderRepository, cache: Cache, ttl_seconds: int) -> None:
        self._inner = inner
        self._cache = cache
        self._ttl = ttl_seconds

    def add(self, order: PurchaseOrder) -> None:
        self._inner.add(order)  # nothing cached yet for a brand-new id

    def save(self, order: PurchaseOrder) -> None:
        self._inner.save(order)
        # Delete, don't update: the next read reloads the truth from the database.
        self._cache.delete(_key(order.id))

    def get(self, order_id: UUID, *, fresh: bool = False) -> PurchaseOrder | None:
        """`fresh=True` skips the cache. Use it before a change, so rules run on real data."""
        if fresh:
            return self._inner.get(order_id, fresh=True)
        cached = self._cache.get(_key(order_id))
        if cached is not None:
            try:
                return PurchaseOrder.model_validate_json(cached)
            except ValidationError:
                # Bad data in the cache is treated like a miss, never trusted.
                logger.warning("Cache entry failed validation, reloading from database")
        order = self._inner.get(order_id)
        if order is not None:  # "not found" is not cached: see README note
            self._cache.set(_key(order_id), order.model_dump_json(), self._ttl)
        return order

    def list_orders(
        self, limit: int, offset: int, supplier_id: int | None = None
    ) -> list[PurchaseOrder]:
        return self._inner.list_orders(limit, offset, supplier_id)  # lists are not cached
