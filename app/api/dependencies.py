"""Things endpoints ask FastAPI to hand them (dependency injection)."""

from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from app.repositories.orders import InMemoryOrderRepository, OrderRepository


@lru_cache
def get_order_repository() -> OrderRepository:
    """One shared repository for the whole process (lru_cache builds it only once)."""
    return InMemoryOrderRepository()


# A reusable "type with instructions": endpoints just write `repo: OrderRepo`.
OrderRepo = Annotated[OrderRepository, Depends(get_order_repository)]
