from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth.models import Role, User


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    # Upper limit: hashing a huge "password" would burn CPU (a cheap denial-of-service).
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 (OAuth2 token type, not a password)
    expires_in: int  # seconds


class MeResponse(BaseModel):
    """Who the server thinks you are. Built field by field, so password_hash cannot leak."""

    id: UUID
    email: str
    role: Role
    supplier_id: int | None

    @classmethod
    def from_user(cls, user: User) -> "MeResponse":
        return cls(id=user.id, email=user.email, role=user.role, supplier_id=user.supplier_id)
