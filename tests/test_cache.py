"""Cache-aside: hits, invalidation, fail-open, and (most important) no leaks across companies."""

from collections.abc import Callable
from uuid import UUID

import pytest
import redis
from fastapi.testclient import TestClient

from app.api.dependencies import get_order_repository
from app.auth.models import User
from app.cache import RedisCache, cache_ttl
from app.main import app
from app.models import OrderLine, PurchaseOrder
from app.repositories.cached_orders import CachedOrderRepository
from app.repositories.orders import InMemoryOrderRepository


class FakeCache:
    """A dict pretending to be Redis. Counts calls so tests can prove what happened."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.sets = 0
        self.deletes = 0

    def get(self, key: str) -> str | None:
        return self.data.get(key)

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self.sets += 1
        self.data[key] = value

    def delete(self, key: str) -> None:
        self.deletes += 1
        self.data.pop(key, None)


class CountingRepo(InMemoryOrderRepository):
    """Counts how many times the 'database' was really read."""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    def get(self, order_id: UUID, *, fresh: bool = False) -> PurchaseOrder | None:
        self.reads += 1
        return super().get(order_id)


def _order(supplier_id: int = 7) -> PurchaseOrder:
    return PurchaseOrder(supplier_id=supplier_id, lines=[OrderLine(part_number="A-1", quantity=2)])


def test_second_read_comes_from_cache() -> None:
    db, cache = CountingRepo(), FakeCache()
    repo = CachedOrderRepository(db, cache, ttl_seconds=60)
    order = _order()
    db.add(order)
    assert repo.get(order.id) == order
    assert repo.get(order.id) == order
    assert db.reads == 1  # the second call never touched the database


def test_unknown_order_is_not_cached() -> None:
    db, cache = CountingRepo(), FakeCache()
    repo = CachedOrderRepository(db, cache, ttl_seconds=60)
    missing = _order().id
    assert repo.get(missing) is None
    assert cache.sets == 0


def test_save_invalidates_the_cached_copy() -> None:
    db, cache = CountingRepo(), FakeCache()
    repo = CachedOrderRepository(db, cache, ttl_seconds=60)
    order = _order()
    repo.add(order)
    repo.get(order.id)
    order.confirm()
    repo.save(order)
    assert cache.deletes == 1
    reloaded = repo.get(order.id)
    assert reloaded is not None
    assert reloaded.status == order.status


def test_fresh_read_skips_the_cache() -> None:
    db, cache = CountingRepo(), FakeCache()
    repo = CachedOrderRepository(db, cache, ttl_seconds=60)
    order = _order()
    db.add(order)
    repo.get(order.id)  # fills the cache
    repo.get(order.id, fresh=True)
    assert db.reads == 2


def test_corrupt_cache_entry_is_ignored() -> None:
    db, cache = CountingRepo(), FakeCache()
    repo = CachedOrderRepository(db, cache, ttl_seconds=60)
    order = _order()
    db.add(order)
    repo.get(order.id)
    key = next(iter(cache.data))
    cache.data[key] = '{"id": "not-a-uuid"}'
    assert repo.get(order.id) == order  # fell back to the database


class BrokenRedis:
    """Every call fails like a Redis that is down."""

    def get(self, *_: object, **__: object) -> str:
        raise redis.ConnectionError("redis://:secret@localhost down")

    set = delete = get


def test_redis_down_is_a_miss_not_an_error(caplog: pytest.LogCaptureFixture) -> None:
    cache = RedisCache(BrokenRedis())  # type: ignore[arg-type]
    assert cache.get("k") is None
    cache.set("k", "v", 60)
    cache.delete("k")
    assert "ConnectionError" in caplog.text
    assert "secret" not in caplog.text  # the error text (and its URL) is never logged


def test_cache_hit_does_not_leak_to_another_company(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Callable[[User], dict[str, str]],
) -> None:
    """Company 7 reads its order (it is now cached). Company 8 must still get 404."""
    db, cache = CountingRepo(), FakeCache()
    app.dependency_overrides[get_order_repository] = lambda: CachedOrderRepository(db, cache, 60)
    order = _order(supplier_id=7)
    db.add(order)
    own = anon_client.get(f"/orders/{order.id}", headers=bearer(people["supplier7"]))
    assert own.status_code == 200
    assert cache.sets == 1
    other = anon_client.get(f"/orders/{order.id}", headers=bearer(people["supplier8"]))
    assert other.status_code == 404
    assert other.json() == {"detail": "Order not found"}


def test_confirm_decides_on_fresh_data_and_clears_cache(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Callable[[User], dict[str, str]],
) -> None:
    db, cache = CountingRepo(), FakeCache()
    app.dependency_overrides[get_order_repository] = lambda: CachedOrderRepository(db, cache, 60)
    order = _order()
    db.add(order)
    buyer = bearer(people["buyer"])
    assert anon_client.get(f"/orders/{order.id}", headers=buyer).json()["status"] == "DRAFT"
    assert anon_client.post(f"/orders/{order.id}/confirm", headers=buyer).status_code == 200
    # The old DRAFT copy is gone, so the next read shows the new status.
    assert anon_client.get(f"/orders/{order.id}", headers=buyer).json()["status"] == "CONFIRMED"


def test_ttl_setting_is_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    assert cache_ttl() == 60
    for bad in ("0", "99999", "abc"):
        monkeypatch.setenv("CACHE_TTL_SECONDS", bad)
        with pytest.raises(RuntimeError):
            cache_ttl()
