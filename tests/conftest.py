from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_order_repository
from app.main import app
from app.repositories.orders import InMemoryOrderRepository


@pytest.fixture(autouse=True)
def jwt_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fake signing key for tests only (not a real secret)."""
    monkeypatch.setenv("JWT_SECRET", "test-only-secret-0123456789-abcdefghijklmnop")
    monkeypatch.delenv("JWT_EXPIRE_MINUTES", raising=False)


@pytest.fixture
def client() -> Generator[TestClient]:
    """A test client wired to a brand-new, empty repository for each test."""
    repo = InMemoryOrderRepository()
    app.dependency_overrides[get_order_repository] = lambda: repo
    yield TestClient(app)
    app.dependency_overrides.clear()
