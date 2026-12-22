"""End to end: HTTP request in, worker run, database and audit log checked.

Nothing is replaced by an in-memory fake. The pieces are real code wired like production:

    TestClient --> FastAPI --> PostgreSQL (real, testcontainers)
                       |--> SQS queue ----> worker (poll_once) --> PostgreSQL
                       '--> DynamoDB audit log (moto: a pretend AWS)

Redis is the one part left out: the cache is optional (no REDIS_URL means no cache).
"""

from collections.abc import Generator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, make_url, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.api.dependencies import get_audit_log, get_document_storage, get_notice_queue
from app.audit.table import create_audit_table, get_dynamodb, table_name
from app.auth.models import Role, User
from app.auth.security import hash_password
from app.db.models import SupplierRow
from app.db.session import get_engine, get_session_factory
from app.main import app
from app.outbox import relay_once
from app.queue.shipments import SqsNoticeQueue, create_shipment_queues, get_sqs, queue_name
from app.repositories.postgres_users import PostgresUserRepository
from app.worker.local import poll_once

if TYPE_CHECKING:
    from mypy_boto3_sqs.client import SQSClient

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("fake_aws")]

PASSWORD = "correct horse battery staple"  # noqa: S105 (a test-only password)
TABLES = "users, documents, outbox, shipments, order_lines, purchase_orders, suppliers"
CACHED = (get_engine, get_session_factory, get_audit_log, get_notice_queue, get_document_storage)


@dataclass
class Stack:
    client: TestClient
    engine: Engine
    sqs: "SQSClient"
    queue_url: str
    supplier_id: int

    def login(self, email: str) -> dict[str, str]:
        """Log in through the real endpoint and return the Authorization header."""
        response = self.client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert response.status_code == 200
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def shipment_status(self, tracking_no: str) -> str:
        with self.engine.connect() as connection:
            return str(
                connection.execute(
                    text("SELECT status FROM shipments WHERE tracking_no = :t"), {"t": tracking_no}
                ).scalar_one()
            )

    def run_relay(self) -> int:
        """The outbox relay: move waiting messages from the database to the SQS queue."""
        queue = SqsNoticeQueue(self.sqs, self.queue_url)
        with Session(self.engine) as session:
            return relay_once(session, queue)

    def run_worker(self) -> int:
        return poll_once(self.sqs, self.queue_url, wait_seconds=0)

    def dlq_size(self) -> int:
        url = self.sqs.get_queue_url(QueueName=f"{queue_name()}-dlq")["QueueUrl"]
        attrs = self.sqs.get_queue_attributes(
            QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"]
        )["Attributes"]
        return int(attrs["ApproximateNumberOfMessages"])


def assert_throwaway_database(url: URL) -> None:
    """TRUNCATE deletes every row, so only ever allow it on the testcontainers database.

    That container's user and database are both "test". Your Compose database uses other names.
    """
    assert (url.username, url.database) == ("test", "test"), "refusing: not the test database"


def _reset(engine: Engine) -> None:
    assert_throwaway_database(engine.url)
    for cached in CACHED:
        cached.cache_clear()
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))


@pytest.fixture
def stack(engine: Engine, postgres_url: str, monkeypatch: pytest.MonkeyPatch) -> Generator[Stack]:
    for name, value in {
        "DATABASE_URL": postgres_url,
        "STORAGE_BACKEND": "postgres",
        "AUDIT_BACKEND": "dynamodb",
        "QUEUE_BACKEND": "sqs",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("REDIS_URL", raising=False)
    _reset(engine)  # these tests really COMMIT, so start from empty tables

    create_audit_table(get_dynamodb(), table_name())
    sqs = get_sqs()
    queue_url = create_shipment_queues(sqs, queue_name())

    with Session(engine) as session:
        supplier = SupplierRow(name="Acme Parts")
        session.add(supplier)
        session.commit()
        users = PostgresUserRepository(session)
        users.add(
            User(email="buyer@example.com", password_hash=hash_password(PASSWORD), role=Role.BUYER)
        )
        users.add(
            User(
                email="supplier@example.com",
                password_hash=hash_password(PASSWORD),
                role=Role.SUPPLIER,
                supplier_id=supplier.id,
            )
        )
        supplier_id = supplier.id

    yield Stack(TestClient(app), engine, sqs, queue_url, supplier_id)
    get_engine().dispose()
    _reset(engine)


def create_confirmed_order(stack: Stack, buyer: dict[str, str]) -> str:
    body = {"supplier_id": stack.supplier_id, "lines": [{"part_number": "BATT-500", "quantity": 4}]}
    created = stack.client.post("/orders", json=body, headers=buyer)
    assert created.status_code == 201
    order_id = str(created.json()["id"])
    confirmed = stack.client.post(f"/orders/{order_id}/confirm", headers=buyer)
    assert confirmed.json()["status"] == "CONFIRMED"
    return order_id


def audit_trail(stack: Stack, buyer: dict[str, str], order_id: str) -> list[dict[str, Any]]:
    response = stack.client.get(f"/orders/{order_id}/audit", headers=buyer)
    assert response.status_code == 200
    trail: list[dict[str, Any]] = response.json()
    return trail


def test_happy_path_order_to_confirmed_shipment(stack: Stack) -> None:
    buyer = stack.login("buyer@example.com")
    supplier = stack.login("supplier@example.com")

    # 1. The buyer creates and confirms an order.
    order_id = create_confirmed_order(stack, buyer)

    # 2. The supplier sends a shipment notice: accepted at once, saved as RECEIVED, queued.
    accepted = stack.client.post(
        f"/orders/{order_id}/shipments", json={"tracking_no": "TRK-100"}, headers=supplier
    )
    assert accepted.status_code == 202
    assert stack.shipment_status("TRK-100") == "RECEIVED"

    # 3. The relay moves the outbox message to the queue; the worker takes it and settles it.
    assert stack.run_relay() == 1
    assert stack.run_worker() == 1
    assert stack.shipment_status("TRK-100") == "CONFIRMED"

    # 4. The audit log tells the whole story, and the last event was made by the system.
    trail = audit_trail(stack, buyer, order_id)
    assert [e["action"] for e in trail] == [
        "ORDER_CREATED",
        "ORDER_CONFIRMED",
        "SHIPMENT_CONFIRMED",
    ]
    assert trail[-1]["actor_role"] == "system"
    assert trail[-1]["details"] == {"tracking_no": "TRK-100"}

    # 5. Nothing is left over: the message was deleted and nothing went to the dead-letter queue.
    assert stack.run_worker() == 0
    assert stack.dlq_size() == 0


def test_sad_path_order_cancelled_before_the_worker_runs(stack: Stack) -> None:
    buyer = stack.login("buyer@example.com")
    supplier = stack.login("supplier@example.com")
    order_id = create_confirmed_order(stack, buyer)

    # The notice is accepted while the order is still confirmed ...
    accepted = stack.client.post(
        f"/orders/{order_id}/shipments", json={"tracking_no": "TRK-200"}, headers=supplier
    )
    assert accepted.status_code == 202

    # ... then the buyer cancels before the worker gets to it.
    cancelled = stack.client.post(f"/orders/{order_id}/cancel", headers=buyer)
    assert cancelled.json()["status"] == "CANCELLED"

    # The worker decides on the real, current order: the shipment is REJECTED, with the reason.
    assert stack.run_relay() == 1
    assert stack.run_worker() == 1
    assert stack.shipment_status("TRK-200") == "REJECTED"
    trail = audit_trail(stack, buyer, order_id)
    assert [e["action"] for e in trail] == [
        "ORDER_CREATED",
        "ORDER_CONFIRMED",
        "ORDER_CANCELLED",
        "SHIPMENT_REJECTED",
    ]
    assert trail[-1]["details"] == {"tracking_no": "TRK-200", "reason": "order_cancelled"}

    # A rejection is a normal answer, not a failure: the message is gone and the DLQ is empty.
    assert stack.run_worker() == 0
    assert stack.dlq_size() == 0


def test_a_notice_survives_a_relay_that_runs_late(stack: Stack) -> None:
    """The API answers 202 and saves the message even though nothing has queued it yet."""
    buyer = stack.login("buyer@example.com")
    supplier = stack.login("supplier@example.com")
    order_id = create_confirmed_order(stack, buyer)
    stack.client.post(
        f"/orders/{order_id}/shipments", json={"tracking_no": "TRK-300"}, headers=supplier
    )
    assert stack.run_worker() == 0  # the relay has not run: the queue is still empty ...
    assert stack.run_relay() == 1  # ... but the message was safe in the database all along
    assert stack.run_worker() == 1
    assert stack.shipment_status("TRK-300") == "CONFIRMED"
    assert stack.run_relay() == 0  # and it is not sent twice


def test_the_cleanup_guard_accepts_only_the_throwaway_database() -> None:
    """Checks the guard on plain URL objects: no connection, nothing is deleted."""
    assert_throwaway_database(make_url("postgresql+psycopg://test:x@localhost:49321/test"))
    for url in (
        "postgresql+psycopg://partflow:x@localhost:5432/partflow",  # a dev-style database
        "postgresql+psycopg://test:x@localhost:5432/partflow",  # right user, wrong database
        "postgresql+psycopg://partflow:x@localhost:5432/test",  # wrong user, right database
    ):
        with pytest.raises(AssertionError):
            assert_throwaway_database(make_url(url))
