import logging
import re

import pytest
from fastapi.testclient import TestClient

from app.core.logging import RequestIdFilter, request_id_var

ACCESS_LOGGER = "app.core.middleware"


def test_every_response_has_a_request_id(client: TestClient) -> None:
    response = client.get("/health")
    assert re.fullmatch(r"[0-9a-f-]{36}", response.headers["x-request-id"])


def test_a_safe_client_supplied_id_is_kept(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Request-ID": "trace-abc-123"})
    assert response.headers["x-request-id"] == "trace-abc-123"


@pytest.mark.parametrize("bad", ["has spaces", "semi;colon", "x" * 65, "<script>"])
def test_an_unsafe_client_supplied_id_is_replaced(client: TestClient, bad: str) -> None:
    response = client.get("/health", headers={"X-Request-ID": bad})
    assert response.headers["x-request-id"] != bad


def test_access_log_has_method_path_status(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
        client.get("/health")
    assert "GET /health -> 200" in caplog.text


def test_logs_never_contain_request_bodies_or_query_strings(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    body = {"supplier_id": 1, "lines": [{"part_number": "SECRET-PART", "quantity": 1}]}
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
        client.post("/orders", json=body)
        client.get("/orders", params={"limit": 5, "offset": 0})
    assert "POST /orders -> 201" in caplog.text
    assert "SECRET-PART" not in caplog.text
    assert "limit" not in caplog.text


def test_filter_stamps_records_with_the_current_request_id() -> None:
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", None, None)
    token = request_id_var.set("req-42")
    try:
        RequestIdFilter().filter(record)
    finally:
        request_id_var.reset(token)
    assert record.request_id == "req-42"  # type: ignore[attr-defined]
