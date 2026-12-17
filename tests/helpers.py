"""Small helpers shared by several test files (fixtures live in conftest.py instead)."""

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from app.auth.models import User

Bearer = Callable[[User], dict[str, str]]  # bearer(user) -> the Authorization header

ORDER: dict[str, Any] = {"supplier_id": 7, "lines": [{"part_number": "A-1", "quantity": 2}]}


def make_order(
    client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    supplier_id: int = 7,
    *,
    confirmed: bool = False,
) -> str:
    """Create an order as the buyer (optionally confirm it) and return its id."""
    headers = bearer(people["buyer"])
    created = client.post("/orders", json={**ORDER, "supplier_id": supplier_id}, headers=headers)
    assert created.status_code == 201
    order_id = str(created.json()["id"])
    if confirmed:
        assert client.post(f"/orders/{order_id}/confirm", headers=headers).status_code == 200
    return order_id
