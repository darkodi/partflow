"""Audit events written by the API, and who may read them."""

from collections.abc import Callable
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.audit.log import AuditAction, InMemoryAuditLog
from app.auth.models import User

ORDER = {"supplier_id": 7, "lines": [{"part_number": "A-1", "quantity": 2}]}


def test_create_confirm_cancel_each_leave_an_event(
    client: TestClient, audit_log: InMemoryAuditLog, people: dict[str, User]
) -> None:
    order_id = UUID(client.post("/orders", json=ORDER).json()["id"])
    client.post(f"/orders/{order_id}/confirm")
    client.post(f"/orders/{order_id}/cancel")
    events = audit_log.for_order(order_id)
    assert [e.action for e in events] == [
        AuditAction.ORDER_CREATED,
        AuditAction.ORDER_CONFIRMED,
        AuditAction.ORDER_CANCELLED,
    ]
    assert events[1].details == {"from": "DRAFT", "to": "CONFIRMED"}
    assert all(e.actor_id == people["buyer"].id for e in events)


def test_a_refused_change_leaves_no_event(client: TestClient, audit_log: InMemoryAuditLog) -> None:
    order_id = UUID(client.post("/orders", json=ORDER).json()["id"])
    client.post(f"/orders/{order_id}/cancel")
    assert client.post(f"/orders/{order_id}/confirm").status_code == 409
    assert len(audit_log.for_order(order_id)) == 2  # created, cancelled. Not the failed confirm.


def test_order_history_endpoint(client: TestClient) -> None:
    order_id = client.post("/orders", json=ORDER).json()["id"]
    client.post(f"/orders/{order_id}/confirm")
    body = client.get(f"/orders/{order_id}/audit").json()
    assert [e["action"] for e in body] == ["ORDER_CREATED", "ORDER_CONFIRMED"]
    assert "email" not in str(body)  # ids and facts only


def test_actor_history_is_admin_only(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Callable[[User], dict[str, str]],
) -> None:
    buyer = bearer(people["buyer"])
    anon_client.post("/orders", json=ORDER, headers=buyer)
    path = f"/audit?actor_id={people['buyer'].id}"
    assert anon_client.get(path).status_code == 401
    assert anon_client.get(path, headers=buyer).status_code == 403
    admin = anon_client.get(path, headers=bearer(people["admin"]))
    assert admin.status_code == 200
    assert [e["action"] for e in admin.json()] == ["ORDER_CREATED"]


@pytest.mark.parametrize("who", ["supplier7", "supplier8"])
def test_suppliers_cannot_read_order_history(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Callable[[User], dict[str, str]],
    who: str,
) -> None:
    order_id = anon_client.post("/orders", json=ORDER, headers=bearer(people["buyer"])).json()["id"]
    response = anon_client.get(f"/orders/{order_id}/audit", headers=bearer(people[who]))
    assert response.status_code == 403


def test_bad_actor_id_is_a_422_not_a_crash(
    anon_client: TestClient, people: dict[str, User], bearer: Callable[[User], dict[str, str]]
) -> None:
    response = anon_client.get("/audit?actor_id=nope", headers=bearer(people["admin"]))
    assert response.status_code == 422


def test_audit_store_outage_is_a_503_not_a_500(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Callable[[User], dict[str, str]],
) -> None:
    from app.api.dependencies import get_audit_log
    from app.audit.log import AuditUnavailableError
    from app.main import app

    class Down(InMemoryAuditLog):
        def for_order(self, order_id: UUID, limit: int = 100):  # type: ignore[no-untyped-def]
            raise AuditUnavailableError

    app.dependency_overrides[get_audit_log] = Down
    response = anon_client.get(f"/orders/{UUID(int=1)}/audit", headers=bearer(people["buyer"]))
    assert response.status_code == 503
    assert response.json() == {"detail": "Audit log unavailable"}
