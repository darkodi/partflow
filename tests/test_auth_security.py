import datetime as dt

import jwt
import pytest

from app.auth.models import Role, User
from app.auth.security import (
    InvalidTokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

SECRET = "test-only-secret-0123456789-abcdefghijklmnop"


def make_user(role: Role = Role.BUYER) -> User:
    return User(
        email="ann@example.com",
        password_hash="x",
        role=role,
        supplier_id=7 if role == Role.SUPPLIER else None,
    )


# --- passwords -----------------------------------------------------------------------------
def test_password_hash_roundtrip() -> None:
    hashed = hash_password("correct horse battery")
    assert hashed != "correct horse battery"
    assert verify_password("correct horse battery", hashed)
    assert not verify_password("wrong", hashed)


def test_same_password_gives_different_hashes() -> None:
    assert hash_password("same-password-1") != hash_password("same-password-1")  # random salt


def test_malformed_stored_hash_is_just_a_mismatch() -> None:
    assert not verify_password("anything", "not-a-hash")


# --- tokens --------------------------------------------------------------------------------
def test_token_roundtrip() -> None:
    user = make_user(Role.SUPPLIER)
    claims = decode_access_token(create_access_token(user))
    assert claims.sub == user.id
    assert claims.role == Role.SUPPLIER


def test_expired_token_is_rejected() -> None:
    long_ago = dt.datetime.now(dt.UTC) - dt.timedelta(hours=2)
    token = create_access_token(make_user(), now=long_ago)  # default life is 30 minutes
    with pytest.raises(InvalidTokenError):
        decode_access_token(token)


def test_token_signed_with_another_key_is_rejected() -> None:
    forged = jwt.encode(
        {
            "iss": "partflow",
            "sub": str(make_user().id),
            "role": "admin",
            "iat": 1,
            "exp": 4102444800,
        },
        "some-other-key-that-is-also-long-enough-1234",
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(forged)


def test_tampered_payload_is_rejected() -> None:
    header, _payload, signature = create_access_token(make_user()).split(".")
    evil = jwt.utils.base64url_encode(b'{"sub":"x","role":"admin"}').decode()
    with pytest.raises(InvalidTokenError):
        decode_access_token(f"{header}.{evil}.{signature}")


def test_alg_none_token_is_rejected() -> None:
    unsigned = jwt.encode({"iss": "partflow", "sub": str(make_user().id)}, None, algorithm="none")
    with pytest.raises(InvalidTokenError):
        decode_access_token(unsigned)


def test_token_from_another_issuer_is_rejected() -> None:
    now = dt.datetime.now(dt.UTC)
    other = jwt.encode(
        {
            "iss": "someone-else",
            "sub": str(make_user().id),
            "role": "buyer",
            "iat": now,
            "exp": now + dt.timedelta(minutes=5),
        },
        SECRET,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(other)


def test_token_without_expiry_is_rejected() -> None:
    no_exp = jwt.encode(
        {"iss": "partflow", "sub": str(make_user().id), "role": "buyer", "iat": 1},
        SECRET,
        algorithm="HS256",
    )
    with pytest.raises(InvalidTokenError):
        decode_access_token(no_exp)


def test_garbage_is_rejected() -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token("not.a.jwt")


def test_short_secret_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "too-short")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_access_token(make_user())


def test_supplier_user_needs_supplier_id() -> None:
    with pytest.raises(ValueError, match="supplier"):
        User(email="s@example.com", password_hash="x", role=Role.SUPPLIER)
    with pytest.raises(ValueError, match="supplier"):
        User(email="b@example.com", password_hash="x", role=Role.BUYER, supplier_id=3)
