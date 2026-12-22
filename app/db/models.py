"""Database tables as Python classes (SQLAlchemy ORM).

These mirror docs/schema.sql. They are "rows", not business objects: the business rules
(state machine, validation) stay in app/models.py. In 3.3 a repository will convert
between the two.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Naming convention: every constraint and index gets a predictable name. Without it, Alembic
# (session 3.3) cannot reliably drop or change constraints later.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    # Python type -> SQL type, set once. Defaults would give us `timestamp` (no time zone),
    # 32-bit `integer` ids and `varchar`; docs/schema.sql uses timestamptz, bigint and text.
    type_annotation_map = {
        dt.datetime: DateTime(timezone=True),
        str: Text,
    }


class SupplierRow(Base):
    __tablename__ = "suppliers"
    __table_args__ = (CheckConstraint("length(name) BETWEEN 1 AND 200", name="name_length"),)

    # Identity(): the database hands out 1, 2, 3... (GENERATED ALWAYS AS IDENTITY).
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    # server_default: the DATABASE fills it in (now()), so every writer gets the same rule.
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class PurchaseOrderRow(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint("status IN ('DRAFT', 'CONFIRMED', 'CANCELLED')", name="status_valid"),
        Index("ix_purchase_orders_supplier_id", "supplier_id"),
        Index("ix_purchase_orders_created_at", "created_at", "id"),
    )

    # The app creates the uuid before saving, so there is no server default.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("suppliers.id"))
    status: Mapped[str] = mapped_column(server_default="DRAFT")
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())

    # cascade="all, delete-orphan": saving/deleting an order also saves/deletes its lines.
    # passive_deletes=True: let Postgres do ON DELETE CASCADE instead of loading every line.
    lines: Mapped[list[OrderLineRow]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="OrderLineRow.id",
    )


class OrderLineRow(Base):
    __tablename__ = "order_lines"
    __table_args__ = (
        CheckConstraint(
            "part_number ~ '^[A-Z0-9-]+$' AND length(part_number) BETWEEN 1 AND 64",
            name="part_number_valid",
        ),
        CheckConstraint("quantity > 0 AND quantity <= 1000000", name="quantity_range"),
        Index("ix_order_lines_order_id", "order_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("purchase_orders.id", ondelete="CASCADE")
    )
    part_number: Mapped[str]
    quantity: Mapped[int]

    order: Mapped[PurchaseOrderRow] = relationship(back_populates="lines")


class ShipmentRow(Base):
    """A supplier's shipment notice ("500 packs ship Tuesday, tracking TRK123")."""

    __tablename__ = "shipments"
    __table_args__ = (
        CheckConstraint("status IN ('RECEIVED', 'CONFIRMED', 'REJECTED')", name="status_valid"),
        Index("ix_shipments_order_id", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_orders.id"))
    # UNIQUE = idempotency key. The same notice sent twice (double click, retry, SQS delivering
    # a message twice) can never create two shipments: the database refuses the second.
    tracking_no: Mapped[str] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(server_default="RECEIVED")
    # JSONB = JSON stored in a binary form Postgres can index and query. We keep the original
    # notice as received, because supplier formats vary and we don't want to lose fields.
    raw_notice: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class OutboxRow(Base):
    """A message waiting to be sent to the queue ("transactional outbox").

    It is written in the SAME database transaction as the shipment it announces, so the two
    exist together or not at all. A separate relay process sends it to SQS and sets sent_at.
    """

    __tablename__ = "outbox"
    __table_args__ = (
        # Partial index: only the unsent rows, so the relay's "what is waiting?" stays fast
        # however many sent rows pile up.
        Index(
            "ix_outbox_unsent",
            "created_at",
            postgresql_where=text("sent_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)  # ids and tracking number only
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[dt.datetime | None] = mapped_column(default=None)


class DocumentRow(Base):
    """A document a supplier attached to an order. The file is in S3; this row is the record."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint("char_length(filename) BETWEEN 1 AND 255", name="filename_length"),
        Index("ix_documents_order_id", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("purchase_orders.id"))
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    filename: Mapped[str]
    content_type: Mapped[str]
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())


class UserRow(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('buyer', 'supplier', 'admin')", name="role_valid"),
        # Emails are stored lower-case, so "Ann@x.com" and "ann@x.com" cannot be two accounts.
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        # A supplier user must belong to a supplier company, and nobody else may.
        CheckConstraint("(role = 'supplier') = (supplier_id IS NOT NULL)", name="supplier_link"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]  # an Argon2 hash, never the password
    role: Mapped[str]
    supplier_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("suppliers.id"))
    created_at: Mapped[dt.datetime] = mapped_column(server_default=func.now())
