"""Who may call what (roles, 401/403) and which orders they may see (ownership)."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.auth.models import User

Bearer = Callable[[User], dict[str, str]]


def line() -> dict[str, Any]:
    return {"part_number": "A-1", "quantity": 5}


def make_order(c: TestClient, people: dict[str, User], bearer: Bearer, supplier_id: int = 7) -> str:
    """Create an order as the buyer and return its id."""
    response = c.post(
        "/orders",
        json={"supplier_id": supplier_id, "lines": [line()]},
        headers=bearer(people["buyer"]),
    )
    assert response.status_code == 201
    return str(response.json()["id"])


# ---- 401: not logged in ----------------------------------------------------------------
ENDPOINTS = [
    ("post", "/orders"),
    ("get", "/orders"),
    ("get", f"/orders/{uuid4()}"),
    ("post", f"/orders/{uuid4()}/confirm"),
    ("post", f"/orders/{uuid4()}/cancel"),
]


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
def test_every_order_endpoint_needs_a_login(
    anon_client: TestClient, method: str, path: str
) -> None:
    response = anon_client.request(method, path)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_login_is_checked_before_the_body_is_validated(anon_client: TestClient) -> None:
    # A garbage body from a stranger gets 401, not 422: strangers learn nothing about our API.
    assert anon_client.post("/orders", json={"nonsense": True}).status_code == 401


def test_health_and_login_stay_public(anon_client: TestClient) -> None:
    assert anon_client.get("/health").status_code == 200
    bad = anon_client.post("/auth/login", json={"email": "x@y.zz", "password": "nope"})
    assert bad.status_code == 401  # reached the login code: it was not blocked


# ---- 403: logged in, wrong role ---------------------------------------------------------
@pytest.mark.parametrize(
    ("who", "expected"), [("buyer", 201), ("admin", 201), ("supplier7", 403), ("supplier8", 403)]
)
def test_who_may_create_orders(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    who: str,
    expected: int,
) -> None:
    response = anon_client.post(
        "/orders",
        json={"supplier_id": 7, "lines": [line()]},
        headers=bearer(people[who]),
    )
    assert response.status_code == expected
    if expected == 403:
        assert response.json() == {"detail": "Forbidden"}


@pytest.mark.parametrize("action", ["confirm", "cancel"])
def test_supplier_cannot_change_orders_even_their_own(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer, action: str
) -> None:
    order_id = make_order(anon_client, people, bearer, supplier_id=7)
    response = anon_client.post(f"/orders/{order_id}/{action}", headers=bearer(people["supplier7"]))
    assert response.status_code == 403
    after = anon_client.get(f"/orders/{order_id}", headers=bearer(people["buyer"]))
    assert after.json()["status"] == "DRAFT"  # nothing changed


@pytest.mark.parametrize("who", ["buyer", "admin"])
def test_buyer_and_admin_can_confirm_and_cancel(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer, who: str
) -> None:
    first = make_order(anon_client, people, bearer)
    second = make_order(anon_client, people, bearer)
    confirmed = anon_client.post(f"/orders/{first}/confirm", headers=bearer(people[who]))
    cancelled = anon_client.post(f"/orders/{second}/cancel", headers=bearer(people[who]))
    assert confirmed.json()["status"] == "CONFIRMED"
    assert cancelled.json()["status"] == "CANCELLED"


# ---- ownership: which orders a supplier may see -----------------------------------------
def test_list_shows_each_supplier_only_their_own_orders(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    for supplier_id in (7, 7, 8):
        make_order(anon_client, people, bearer, supplier_id)

    def visible(who: str) -> list[int]:
        response = anon_client.get("/orders", headers=bearer(people[who]))
        return [o["supplier_id"] for o in response.json()]

    assert visible("supplier7") == [7, 7]
    assert visible("supplier8") == [8]
    assert len(visible("buyer")) == len(visible("admin")) == 3


def test_paging_counts_only_the_orders_the_supplier_may_see(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    ids = {}
    for name, supplier_id in [("a", 7), ("x", 8), ("b", 7), ("y", 8), ("c", 7)]:
        ids[name] = make_order(anon_client, people, bearer, supplier_id)
    page = anon_client.get("/orders?limit=1&offset=1", headers=bearer(people["supplier7"]))
    assert [o["id"] for o in page.json()] == [ids["b"]]  # 2nd of THEIR orders, not 2nd overall


def test_supplier_can_read_own_order(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    order_id = make_order(anon_client, people, bearer, supplier_id=7)
    response = anon_client.get(f"/orders/{order_id}", headers=bearer(people["supplier7"]))
    assert response.status_code == 200


def test_another_suppliers_order_looks_exactly_like_a_missing_one(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    order_id = make_order(anon_client, people, bearer, supplier_id=7)
    headers = bearer(people["supplier8"])
    foreign = anon_client.get(f"/orders/{order_id}", headers=headers)
    missing = anon_client.get(f"/orders/{uuid4()}", headers=headers)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()  # no hint that the order exists
