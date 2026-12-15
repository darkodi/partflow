"""Privacy rules, as tests: personal data and secrets must not reach logs or caches."""

import logging
from collections.abc import Callable
from io import StringIO

import pytest
from fastapi.testclient import TestClient

from app.auth.models import User
from app.core.logging import RedactingFormatter, redact
from app.db.session import build_engine

PASSWORD = "correct-horse-battery-staple"


def test_redact_masks_each_kind_of_secret() -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"
    masked = redact(
        "user ann@example.com sent "
        f"{jwt} with $argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA "
        "to postgresql+psycopg://partflow:hunter2@localhost/db"
    )
    for leaked in ("ann@example.com", "eyJhbGci", "argon2id", "hunter2"):
        assert leaked not in masked
    assert "[email]" in masked
    assert "localhost/db" in masked  # harmless context is kept


def test_traceback_text_is_redacted_too() -> None:
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(RedactingFormatter("%(message)s"))
    logger = logging.getLogger("privacy-test")
    logger.addHandler(handler)
    logger.propagate = False
    try:
        raise ValueError("Key (email)=(ann@example.com) already exists.")
    except ValueError:
        logger.exception("Unhandled error")
    assert "ann@example.com" not in stream.getvalue()
    assert "Traceback" in stream.getvalue()  # the useful part survives


def test_database_errors_do_not_carry_row_values() -> None:
    engine = build_engine("postgresql+psycopg://u:p@localhost/db")
    assert engine.hide_parameters is True


def test_login_logs_contain_no_email_or_password(
    anon_client: TestClient, people: dict[str, User], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        anon_client.post("/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
        anon_client.post("/auth/login", json={"email": "buyer@example.com", "password": PASSWORD})
    assert "@example.com" not in caplog.text
    assert PASSWORD not in caplog.text


def test_token_never_appears_in_logs(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    token = client.headers["Authorization"].removeprefix("Bearer ")
    with caplog.at_level(logging.DEBUG):
        client.get("/orders")
        client.get("/orders", headers={"Authorization": "Bearer " + token[:-3] + "abc"})
    assert token not in caplog.text
    assert token[:-3] not in caplog.text


def test_responses_are_not_cacheable_and_not_sniffable(client: TestClient) -> None:
    response = client.get("/orders")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_me_never_returns_the_password_hash(
    client: TestClient, bearer: Callable[[User], dict[str, str]], people: dict[str, User]
) -> None:
    body = client.get("/auth/me").json()
    assert set(body) == {"id", "email", "role", "supplier_id"}
