import logging

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import CurrentUser, UserRepo
from app.auth.security import DUMMY_HASH, create_access_token, token_ttl, verify_password
from app.schemas.auth import LoginRequest, MeResponse, TokenResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
def login(body: LoginRequest, users: UserRepo) -> TokenResponse:
    user = users.get_by_email(body.email)
    # Always run ONE password check, even for an unknown email (see DUMMY_HASH).
    password_ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if user is None or not password_ok:
        # No email in the log (personal data), and one message for both cases.
        logger.info("Login failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    logger.info("Login ok user_id=%s", user.id)
    return TokenResponse(
        access_token=create_access_token(user), expires_in=int(token_ttl().total_seconds())
    )


@router.get("/me")
def me(user: CurrentUser) -> MeResponse:
    """Who am I? Handy to check a token works."""
    return MeResponse.from_user(user)
