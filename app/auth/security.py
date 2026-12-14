"""Password hashing and JWT access tokens. No web code here, so it is easy to test."""

import datetime as dt
import logging
import os
from uuid import UUID

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import PwdlibError
from pydantic import BaseModel, ValidationError

from app.auth.models import Role, User

logger = logging.getLogger(__name__)

ALGORITHM = "HS256"  # HMAC with SHA-256: ONE shared secret both signs and verifies
ISSUER = "partflow"  # "iss" claim: which service made this token

# --- passwords ----------------------------------------------------------------------------
# Argon2id: deliberately slow and memory-hungry, so guessing millions of passwords per second
# on GPUs is not possible. It adds a random "salt" per password, so two users with the same
# password get different hashes. (Never use plain SHA-256 or MD5 for passwords.)
_hasher = PasswordHash.recommended()

# A real hash of a throwaway password. When a login names an email that does not exist, we
# still verify against this, so "unknown email" takes as long as "wrong password".
# Otherwise the response time would reveal which emails are registered.
DUMMY_HASH = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password, password_hash)
    except PwdlibError:
        # Malformed stored hash. Treat as "no match" instead of crashing the login.
        logger.error("Stored password hash could not be verified")
        return False


# --- tokens -------------------------------------------------------------------------------
class InvalidTokenError(Exception):
    """The token is missing, malformed, forged, expired or from someone else."""


class TokenClaims(BaseModel):
    sub: UUID  # "subject": the user id
    role: Role  # for the client's convenience. The server never trusts it (see dependencies).


def _secret() -> str:
    """The signing key comes from the environment: anyone who has it can forge any token."""
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 32:  # HS256 needs a long random key. Never log or print it.
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters (see .env.example)")
    return secret


def token_ttl() -> dt.timedelta:
    minutes = int(os.environ.get("JWT_EXPIRE_MINUTES", "30"))
    return dt.timedelta(minutes=min(max(minutes, 1), 24 * 60))


def create_access_token(user: User, now: dt.datetime | None = None) -> str:
    issued = now or dt.datetime.now(dt.UTC)
    payload = {
        "iss": ISSUER,
        "sub": str(user.id),
        "role": user.role.value,
        "iat": issued,
        "exp": issued + token_ttl(),  # a stolen token stops working on its own
    }
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def decode_access_token(token: str) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            _secret(),
            # Pin the algorithm. Never let the token say how it should be verified:
            # that is how the "alg: none" and algorithm-confusion attacks work.
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
        return TokenClaims.model_validate(payload)
    except (jwt.PyJWTError, ValidationError) as exc:
        # Log only the kind of failure, never the token itself.
        logger.info("Token rejected: %s", type(exc).__name__)
        raise InvalidTokenError from exc
