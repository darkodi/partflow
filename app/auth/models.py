"""Who can use the API: users and their roles."""

from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Role(StrEnum):
    BUYER = "buyer"  # creates and manages purchase orders
    SUPPLIER = "supplier"  # sees only the orders addressed to their company
    ADMIN = "admin"
    # Not a person: the actor in the audit log for automatic work (the shipment worker).
    # No user can have this role: the users table does not allow it.
    SYSTEM = "system"


class User(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID = Field(default_factory=uuid4)
    email: str = Field(min_length=3, max_length=254)
    # Only the HASH is stored, never the password. See app/auth/security.py.
    password_hash: str
    role: Role
    # Which supplier company a `supplier` user belongs to. Used for ownership checks in 5.2.
    supplier_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def supplier_users_need_a_supplier(self) -> "User":
        # The same rule exists as a CHECK constraint in the database (last line of defence).
        if (self.role == Role.SUPPLIER) != (self.supplier_id is not None):
            raise ValueError("supplier users need a supplier_id, other roles must not have one")
        return self
