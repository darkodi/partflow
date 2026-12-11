from fastapi.testclient import TestClient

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
