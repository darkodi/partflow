"""POST /orders/{id}/shipments: who may send a notice, and what happens to it."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_notice_queue
from app.auth.models import User
from app.main import app
from app.queue.shipments import InMemoryNoticeQueue, QueueUnavailableError, ShipmentNotice
from tests.helpers import ORDER, Bearer, make_order

NOTICE = {"tracking_no": "TRK-1"}


def test_supplier_notice_is_accepted_and_queued(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    notice_queue: InMemoryNoticeQueue,
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    response = anon_client.post(
        f"/orders/{order_id}/shipments", json=NOTICE, headers=bearer(people["supplier7"])
    )
    assert response.status_code == 202
    assert response.json() == {"order_id": order_id, "tracking_no": "TRK-1", "status": "RECEIVED"}
    assert notice_queue.sent == [ShipmentNotice(order_id=UUID(order_id), tracking_no="TRK-1")]


def test_the_same_notice_twice_is_accepted_and_queued_again(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    notice_queue: InMemoryNoticeQueue,
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    headers = bearer(people["supplier7"])
    first = anon_client.post(f"/orders/{order_id}/shipments", json=NOTICE, headers=headers)
    second = anon_client.post(f"/orders/{order_id}/shipments", json=NOTICE, headers=headers)
    assert first.status_code == second.status_code == 202
    assert len(notice_queue.sent) == 2  # the retry repairs a lost message; the worker dedupes


def test_a_tracking_number_of_another_order_is_a_409(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    first = make_order(anon_client, people, bearer, confirmed=True)
    second = make_order(anon_client, people, bearer, confirmed=True)
    headers = bearer(people["supplier7"])
    anon_client.post(f"/orders/{first}/shipments", json=NOTICE, headers=headers)
    response = anon_client.post(f"/orders/{second}/shipments", json=NOTICE, headers=headers)
    assert response.status_code == 409


def test_another_suppliers_order_looks_missing(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    response = anon_client.post(
        f"/orders/{order_id}/shipments", json=NOTICE, headers=bearer(people["supplier8"])
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Order not found"}


def test_an_order_that_is_not_confirmed_cannot_ship(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    draft = anon_client.post("/orders", json=ORDER, headers=bearer(people["buyer"])).json()["id"]
    response = anon_client.post(
        f"/orders/{draft}/shipments", json=NOTICE, headers=bearer(people["supplier7"])
    )
    assert response.status_code == 409


@pytest.mark.parametrize("who", ["buyer", "admin"])
def test_only_suppliers_may_send_notices(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer, who: str
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    response = anon_client.post(
        f"/orders/{order_id}/shipments", json=NOTICE, headers=bearer(people[who])
    )
    assert response.status_code == 403


def test_no_token_is_a_401(anon_client: TestClient) -> None:
    assert anon_client.post(f"/orders/{UUID(int=1)}/shipments", json=NOTICE).status_code == 401


@pytest.mark.parametrize(
    "body", [{}, {"tracking_no": ""}, {"tracking_no": "a;b"}, {"tracking_no": "A", "x": 1}]
)
def test_bad_notices_are_a_422(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer, body: dict[str, str]
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    response = anon_client.post(
        f"/orders/{order_id}/shipments", json=body, headers=bearer(people["supplier7"])
    )
    assert response.status_code == 422


def test_a_queue_outage_is_a_503_and_a_retry_works(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    notice_queue: InMemoryNoticeQueue,
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    headers = bearer(people["supplier7"])

    class Down:
        def send(self, notice: ShipmentNotice) -> None:
            raise QueueUnavailableError

    app.dependency_overrides[get_notice_queue] = Down
    down = anon_client.post(f"/orders/{order_id}/shipments", json=NOTICE, headers=headers)
    assert down.status_code == 503

    app.dependency_overrides[get_notice_queue] = lambda: notice_queue
    retry = anon_client.post(f"/orders/{order_id}/shipments", json=NOTICE, headers=headers)
    assert retry.status_code == 202
    assert len(notice_queue.sent) == 1


def test_a_buyer_sees_the_shipments_of_their_order(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    anon_client.post(
        f"/orders/{order_id}/shipments", json=NOTICE, headers=bearer(people["supplier7"])
    )
    response = anon_client.get(f"/orders/{order_id}/shipments", headers=bearer(people["buyer"]))
    assert response.status_code == 200
    [shipment] = response.json()
    assert shipment["tracking_no"] == "TRK-1"
    assert shipment["status"] == "RECEIVED"
    assert "raw_notice" not in shipment  # the original notice stays inside


def test_an_order_with_no_shipments_gives_an_empty_list(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    response = anon_client.get(f"/orders/{order_id}/shipments", headers=bearer(people["buyer"]))
    assert response.status_code == 200
    assert response.json() == []


def test_shipments_of_someone_elses_order_look_missing(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer
) -> None:
    order_id = make_order(anon_client, people, bearer, confirmed=True)
    other = anon_client.get(f"/orders/{order_id}/shipments", headers=bearer(people["supplier8"]))
    assert other.status_code == 404
    assert anon_client.get(f"/orders/{order_id}/shipments").status_code == 401
