from app.health import service_status


def test_service_status_is_ok() -> None:
    assert service_status() == {"status": "ok", "service": "partflow"}
