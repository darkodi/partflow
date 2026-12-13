"""Things endpoints ask FastAPI to hand them (dependency injection)."""

import os
from collections.abc import Generator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from app.db.session import get_session_factory
from app.repositories.orders import InMemoryOrderRepository, OrderRepository
from app.repositories.postgres_orders import PostgresOrderRepository


@lru_cache
def _memory_repository() -> InMemoryOrderRepository:
    """One shared repository for the whole process (lru_cache builds it only once)."""
    return InMemoryOrderRepository()


def get_order_repository() -> Generator[OrderRepository]:
    """Pick the store from STORAGE_BACKEND: "memory" (default) or "postgres".

    The endpoints never know which one they got: both follow the OrderRepository contract.
    For Postgres, a new session (and so a pooled connection) lives for exactly one request.
    """
    backend = os.environ.get("STORAGE_BACKEND", "memory")
    if backend == "memory":
        yield _memory_repository()
    elif backend == "postgres":
        with get_session_factory()() as session:
            yield PostgresOrderRepository(session)
    else:
        raise RuntimeError(f"unknown STORAGE_BACKEND {backend!r} (use 'memory' or 'postgres')")


# A reusable "type with instructions": endpoints just write `repo: OrderRepo`.
OrderRepo = Annotated[OrderRepository, Depends(get_order_repository)]
