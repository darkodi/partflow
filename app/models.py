"""Core domain models: purchase orders and their lines."""

from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OrderStatus(StrEnum):
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class InvalidTransitionError(Exception):
    """Raised when an order is asked to move to a status it cannot reach."""

    def __init__(self, current: OrderStatus, target: OrderStatus) -> None:
        super().__init__(f"cannot go from {current} to {target}")
        self.current = current
        self.target = target


class OrderLine(BaseModel):
    """One part and how many we want. Immutable: a line never changes after creation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    part_number: str = Field(min_length=1, max_length=64, pattern=r"^[A-Z0-9-]+$")
    quantity: int = Field(gt=0, le=1_000_000)

    @field_validator("part_number", mode="before")
    @classmethod
    def normalize_part_number(cls, value: object) -> object:
        """Trim and uppercase first, so 'batt-500 ' becomes 'BATT-500' before the pattern check."""
        if isinstance(value, str):
            return value.strip().upper()
        return value  # not a string: let Pydantic raise its normal error


class PurchaseOrder(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    supplier_id: int = Field(gt=0)
    lines: list[OrderLine] = Field(min_length=1)
    status: OrderStatus = OrderStatus.DRAFT

    @property  # A @property is derived (not stored) data. It's recomputed on every read from lines.
    def total_quantity(self) -> int:
        return sum(line.quantity for line in self.lines)

    def confirm(self) -> None:
        """The buyer (or an admin) confirms the order. Only a DRAFT can be confirmed."""
        if self.status is not OrderStatus.DRAFT:
            raise InvalidTransitionError(self.status, OrderStatus.CONFIRMED)
        self.status = OrderStatus.CONFIRMED

    def cancel(self) -> None:
        """Cancel the order. Allowed from DRAFT or CONFIRMED, not twice."""
        if self.status is OrderStatus.CANCELLED:
            raise InvalidTransitionError(self.status, OrderStatus.CANCELLED)
        self.status = OrderStatus.CANCELLED
