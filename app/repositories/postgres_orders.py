"""Orders stored in PostgreSQL. Same contract as InMemoryOrderRepository."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.db.models import OrderLineRow, PurchaseOrderRow
from app.models import OrderLine, OrderStatus, PurchaseOrder
from app.repositories.orders import UnknownSupplierError

SUPPLIER_FK = "fk_purchase_orders_supplier_id_suppliers"


def _to_domain(row: PurchaseOrderRow) -> PurchaseOrder:
    """Database row -> business object (validated again by Pydantic on the way in)."""
    return PurchaseOrder(
        id=row.id,
        supplier_id=row.supplier_id,
        status=OrderStatus(row.status),
        lines=[OrderLine(part_number=ln.part_number, quantity=ln.quantity) for ln in row.lines],
    )


class PostgresOrderRepository:
    """One instance per request: it wraps that request's session.

    Each public method is one transaction: it commits on success. If anything fails the
    session is rolled back, so the database never holds a half-saved order.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, order: PurchaseOrder) -> None:
        row = PurchaseOrderRow(
            id=order.id,
            supplier_id=order.supplier_id,
            status=order.status.value,
            lines=[
                OrderLineRow(part_number=ln.part_number, quantity=ln.quantity) for ln in order.lines
            ],
        )
        self._session.add(row)
        try:
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            # Ask Postgres WHICH constraint failed instead of guessing from the message text.
            diag = getattr(exc.orig, "diag", None)
            if getattr(diag, "constraint_name", None) == SUPPLIER_FK:
                raise UnknownSupplierError from exc
            raise

    def save(self, order: PurchaseOrder) -> None:
        """Store the new status of an existing order."""
        row = self._session.get(PurchaseOrderRow, order.id)
        if row is None:
            raise LookupError("order does not exist")
        row.status = order.status.value
        row.updated_at = func.now()  # the database clock, same as created_at
        self._session.commit()

    def get(self, order_id: UUID, *, fresh: bool = False) -> PurchaseOrder | None:
        row = self._session.get(PurchaseOrderRow, order_id)
        return _to_domain(row) if row else None

    def list_orders(
        self, limit: int, offset: int, supplier_id: int | None = None
    ) -> list[PurchaseOrder]:
        stmt = select(PurchaseOrderRow)
        if supplier_id is not None:
            # The filter runs INSIDE the database, so other suppliers' rows are never loaded.
            stmt = stmt.where(PurchaseOrderRow.supplier_id == supplier_id)
        stmt = (
            stmt
            # Same columns as ix_purchase_orders_created_at: oldest first, `id` breaks ties.
            .order_by(PurchaseOrderRow.created_at, PurchaseOrderRow.id)
            .limit(limit)
            .offset(offset)
            # Load all lines of these orders in ONE extra query (not one query per order).
            .options(selectinload(PurchaseOrderRow.lines))
        )
        return [_to_domain(row) for row in self._session.scalars(stmt)]
