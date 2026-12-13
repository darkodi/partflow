from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import register_error_handlers
from app.models import PurchaseOrder
from app.repositories.orders import InMemoryOrderRepository


def create(client: TestClient) -> dict[str, Any]:
    body = {"supplier_id": 7, "lines": [{"part_number": "BATT-500", "quantity": 5}]}
    response = client.post("/orders", json=body)
    assert response.status_code == 201
    created: dict[str, Any] = response.json()
    return created


# ---- 409: state transitions ------------------------------------------------


def test_confirm_moves_draft_to_confirmed(client: TestClient) -> None:
    order = create(client)
    response = client.post(f"/orders/{order['id']}/confirm")
    assert response.status_code == 200
    assert response.json()["status"] == "CONFIRMED"
    # and it was saved
    assert client.get(f"/orders/{order['id']}").json()["status"] == "CONFIRMED"


def test_confirm_twice_gives_409(client: TestClient) -> None:
    order = create(client)
    client.post(f"/orders/{order['id']}/confirm")
    response = client.post(f"/orders/{order['id']}/confirm")
    assert response.status_code == 409
    assert response.json() == {"detail": "cannot go from CONFIRMED to CONFIRMED"}


def test_cancel_then_confirm_gives_409(client: TestClient) -> None:
    order = create(client)
    assert client.post(f"/orders/{order['id']}/cancel").status_code == 200
    assert client.post(f"/orders/{order['id']}/confirm").status_code == 409


def test_cancel_twice_gives_409(client: TestClient) -> None:
    order = create(client)
    client.post(f"/orders/{order['id']}/cancel")
    assert client.post(f"/orders/{order['id']}/cancel").status_code == 409


def test_confirm_unknown_order_gives_404(client: TestClient) -> None:
    response = client.post("/orders/00000000-0000-0000-0000-000000000000/confirm")
    assert response.status_code == 404


# ---- 422: no echo of client input ------------------------------------------


def test_422_does_not_echo_the_clients_input(client: TestClient) -> None:
    bad = {"supplier_id": 1, "lines": [{"part_number": "my secret value", "quantity": 1}]}
    response = client.post("/orders", json=bad)
    assert response.status_code == 422
    assert "my secret value" not in response.text
    error = response.json()["detail"][0]
    assert set(error) == {"type", "loc", "msg"}  # no "input", no "ctx"


def test_422_still_says_where_the_problem_is(client: TestClient) -> None:
    bad = {"supplier_id": 1, "lines": [{"part_number": "A-1", "quantity": 0}]}
    error = client.post("/orders", json=bad).json()["detail"][0]
    assert error["loc"] == ["body", "lines", 0, "quantity"]


# ---- 500: unexpected errors ------------------------------------------------


def test_unexpected_error_gives_generic_500_without_details() -> None:
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/boom")
    def boom() -> dict[str, Any]:
        raise RuntimeError("db password is hunter2")

    response = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    assert "hunter2" not in response.text


def test_unknown_supplier_is_422_not_500(client: TestClient) -> None:
    from app.api.dependencies import get_order_repository
    from app.main import app
    from app.repositories.orders import UnknownSupplierError

    class RejectingRepo(InMemoryOrderRepository):
        def add(self, order: PurchaseOrder) -> None:
            raise UnknownSupplierError

    app.dependency_overrides[get_order_repository] = lambda: RejectingRepo()
    response = client.post(
        "/orders", json={"supplier_id": 999, "lines": [{"part_number": "A-1", "quantity": 1}]}
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Unknown supplier"}
