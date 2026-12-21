import pytest
from fastapi.testclient import TestClient

from app.db.session import get_engine
from app.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "partflow"}


def test_unknown_path_is_404() -> None:
    assert client.get("/nope").status_code == 404


def test_wrong_method_is_405() -> None:
    assert client.post("/health").status_code == 405


def test_openapi_docs_describe_the_health_endpoint() -> None:
    spec = client.get("/openapi.json").json()
    assert "/health" in spec["paths"]


def test_ready_is_ok_with_the_in_memory_backend() -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_ready_is_503_when_the_database_is_down_and_leaks_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STORAGE_BACKEND", "postgres")
    # Port 1 refuses connections, so this is "database down". The password must not leak.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:secret-pw@127.0.0.1:1/db")
    get_engine.cache_clear()
    try:
        response = client.get("/ready")
    finally:
        get_engine.cache_clear()
    assert response.status_code == 503
    assert response.json() == {"status": "not ready"}
    assert "secret-pw" not in response.text
