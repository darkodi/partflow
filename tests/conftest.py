from collections.abc import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from app.api.dependencies import (
    get_audit_log,
    get_notice_queue,
    get_order_repository,
    get_shipment_store,
    get_user_repository,
)
from app.audit.log import InMemoryAuditLog
from app.auth.models import Role, User
from app.auth.security import create_access_token
from app.main import app
from app.queue.shipments import InMemoryNoticeQueue
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.shipments import InMemoryShipmentStore
from app.repositories.users import InMemoryUserRepository


@pytest.fixture(autouse=True)
def jwt_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fake signing key for tests only (not a real secret)."""
    monkeypatch.setenv("JWT_SECRET", "test-only-secret-0123456789-abcdefghijklmnop")
    monkeypatch.delenv("JWT_EXPIRE_MINUTES", raising=False)


@pytest.fixture
def people() -> dict[str, User]:
    """One user per role, plus two suppliers from different companies."""
    return {
        "buyer": User(email="buyer@example.com", password_hash="x", role=Role.BUYER),
        "admin": User(email="admin@example.com", password_hash="x", role=Role.ADMIN),
        "supplier7": User(
            email="s7@example.com", password_hash="x", role=Role.SUPPLIER, supplier_id=7
        ),
        "supplier8": User(
            email="s8@example.com", password_hash="x", role=Role.SUPPLIER, supplier_id=8
        ),
    }


def _bearer(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user)}"}


@pytest.fixture
def bearer() -> Callable[[User], dict[str, str]]:
    """Make the Authorization header for a user: bearer(people["buyer"])."""
    return _bearer


@pytest.fixture
def audit_log() -> InMemoryAuditLog:
    return InMemoryAuditLog()


@pytest.fixture
def notice_queue() -> InMemoryNoticeQueue:
    return InMemoryNoticeQueue()


@pytest.fixture
def anon_client(
    people: dict[str, User], audit_log: InMemoryAuditLog, notice_queue: InMemoryNoticeQueue
) -> Generator[TestClient]:
    """A client with NO login, wired to fresh in-memory stores that already hold `people`."""
    orders = InMemoryOrderRepository()
    users = InMemoryUserRepository()
    for person in people.values():
        users.add(person)
    app.dependency_overrides[get_order_repository] = lambda: orders
    app.dependency_overrides[get_user_repository] = lambda: users
    shipments = InMemoryShipmentStore()
    app.dependency_overrides[get_audit_log] = lambda: audit_log
    app.dependency_overrides[get_shipment_store] = lambda: shipments
    app.dependency_overrides[get_notice_queue] = lambda: notice_queue
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def client(anon_client: TestClient, people: dict[str, User]) -> TestClient:
    """The same client, logged in as a buyer. Most order tests just need this."""
    anon_client.headers.update(_bearer(people["buyer"]))
    return anon_client


@pytest.fixture
def fake_aws(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    """A pretend AWS (moto) with fake credentials. Files that need it say:

    pytestmark = pytest.mark.usefixtures("fake_aws")
    """
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")  # fake, accepted by moto only
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        yield
