import datetime as dt
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_user_repository
from app.auth.models import Role, User
from app.auth.security import create_access_token, hash_password
from app.main import app
from app.repositories.users import InMemoryUserRepository

PASSWORD = "correct horse battery"


@pytest.fixture
def users() -> Generator[InMemoryUserRepository]:
    repo = InMemoryUserRepository()
    repo.add(User(email="ann@example.com", password_hash=hash_password(PASSWORD), role=Role.BUYER))
    app.dependency_overrides[get_user_repository] = lambda: repo
    yield repo
    app.dependency_overrides.clear()


def test_login_returns_a_working_token(
    anon_client: TestClient, users: InMemoryUserRepository
) -> None:
    response = anon_client.post(
        "/auth/login", json={"email": "ann@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 30 * 60
    me = anon_client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "ann@example.com"
    assert me.json()["role"] == "buyer"
    assert "password" not in me.text  # neither the password nor its hash is ever returned


def test_email_is_case_insensitive(anon_client: TestClient, users: InMemoryUserRepository) -> None:
    response = anon_client.post(
        "/auth/login", json={"email": " ANN@Example.com ", "password": PASSWORD}
    )
    assert response.status_code == 200


def test_wrong_password_and_unknown_email_look_identical(
    anon_client: TestClient, users: InMemoryUserRepository
) -> None:
    wrong = anon_client.post("/auth/login", json={"email": "ann@example.com", "password": "nope"})
    unknown = anon_client.post("/auth/login", json={"email": "who@example.com", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid credentials"}
    assert wrong.headers["www-authenticate"] == "Bearer"


def test_login_rejects_unknown_fields_and_huge_passwords(
    anon_client: TestClient, users: InMemoryUserRepository
) -> None:
    extra = anon_client.post(
        "/auth/login", json={"email": "ann@example.com", "password": PASSWORD, "role": "admin"}
    )
    huge = anon_client.post(
        "/auth/login", json={"email": "ann@example.com", "password": "x" * 5000}
    )
    assert extra.status_code == huge.status_code == 422


def test_failed_login_does_not_log_the_email(
    anon_client: TestClient, users: InMemoryUserRepository, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO"):
        anon_client.post("/auth/login", json={"email": "ann@example.com", "password": "nope"})
    assert "ann@example.com" not in caplog.text
    assert "nope" not in caplog.text


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer garbage"},
        {"Authorization": "Basic YW5uOnB3"},
        {"Authorization": "Bearer "},
    ],
)
def test_me_requires_a_valid_token(
    anon_client: TestClient, users: InMemoryUserRepository, headers: dict[str, str]
) -> None:
    response = anon_client.get("/auth/me", headers=headers)
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert response.headers["www-authenticate"] == "Bearer"


def test_expired_token_gets_401(anon_client: TestClient, users: InMemoryUserRepository) -> None:
    ann = users.get_by_email("ann@example.com")
    assert ann is not None
    old = create_access_token(ann, now=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2))
    assert (
        anon_client.get("/auth/me", headers={"Authorization": f"Bearer {old}"}).status_code == 401
    )


def test_token_of_a_deleted_user_stops_working(anon_client: TestClient) -> None:
    ghost = User(email="ghost@example.com", password_hash="x", role=Role.BUYER)
    token = create_access_token(ghost)  # valid signature, but the user is not in the store
    app.dependency_overrides[get_user_repository] = lambda: InMemoryUserRepository()
    response = anon_client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
