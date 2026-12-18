"""The Postgres repositories against a real database: queries, constraints, idempotency."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import Role, User
from app.db.models import SupplierRow
from app.models import OrderLine, OrderStatus, PurchaseOrder
from app.repositories.documents import Document, PostgresDocumentRepository
from app.repositories.orders import UnknownSupplierError
from app.repositories.postgres_orders import PostgresOrderRepository
from app.repositories.postgres_users import PostgresUserRepository
from app.repositories.shipments import (
    PostgresShipmentStore,
    ShipmentNotFoundError,
    TrackingNumberConflictError,
)
from app.repositories.users import DuplicateEmailError

pytestmark = pytest.mark.integration


def new_order(supplier_id: int, *, part: str = "A-1") -> PurchaseOrder:
    return PurchaseOrder(supplier_id=supplier_id, lines=[OrderLine(part_number=part, quantity=3)])


# ---- orders ----------------------------------------------------------------------------
def test_an_order_with_its_lines_round_trips(db_session: Session, supplier_id: int) -> None:
    repo = PostgresOrderRepository(db_session)
    order = PurchaseOrder(
        supplier_id=supplier_id,
        lines=[OrderLine(part_number="A-1", quantity=3), OrderLine(part_number="B-2", quantity=5)],
    )
    repo.add(order)
    db_session.expire_all()  # forget what the session holds, so get() really reads the database
    loaded = repo.get(order.id)
    assert loaded is not None
    assert loaded.model_dump() == order.model_dump()


def test_an_order_for_an_unknown_supplier_is_refused_by_the_database(db_session: Session) -> None:
    with pytest.raises(UnknownSupplierError):
        PostgresOrderRepository(db_session).add(new_order(supplier_id=999_999))


def test_saving_a_confirmed_order_persists_the_new_status(
    db_session: Session, supplier_id: int
) -> None:
    repo = PostgresOrderRepository(db_session)
    order = new_order(supplier_id)
    repo.add(order)
    order.confirm()
    repo.save(order)
    db_session.expire_all()
    loaded = repo.get(order.id)
    assert loaded is not None
    assert loaded.status == OrderStatus.CONFIRMED


def test_paging_never_repeats_or_skips_an_order(db_session: Session, supplier_id: int) -> None:
    repo = PostgresOrderRepository(db_session)
    orders = [new_order(supplier_id) for _ in range(5)]
    for order in orders:
        repo.add(order)
    pages = [repo.list_orders(limit=2, offset=offset) for offset in (0, 2, 4)]
    seen = [o.id for page in pages for o in page]
    assert sorted(seen) == sorted(o.id for o in orders)  # all five, each exactly once
    # Inside one test transaction every created_at is identical, so only the `id` tie-break
    # keeps the order stable. That is why the index is (created_at, id).
    assert seen == sorted(seen)


def test_listing_by_supplier_only_returns_that_suppliers_orders(
    db_session: Session, supplier_id: int
) -> None:
    other = SupplierRow(name="Other Co")
    db_session.add(other)
    db_session.commit()
    repo = PostgresOrderRepository(db_session)
    mine, theirs = new_order(supplier_id), new_order(other.id)
    repo.add(mine)
    repo.add(theirs)
    assert [o.id for o in repo.list_orders(10, 0, supplier_id=supplier_id)] == [mine.id]


# ---- shipments -------------------------------------------------------------------------
def test_recording_the_same_notice_twice_creates_one_shipment(
    db_session: Session, supplier_id: int
) -> None:
    PostgresOrderRepository(db_session).add(order := new_order(supplier_id))
    store = PostgresShipmentStore(db_session)
    assert store.record(order.id, "TRK-1", {"carrier": "DHL"}) is True
    assert store.record(order.id, "TRK-1", {"carrier": "DHL"}) is False


def test_a_tracking_number_cannot_be_reused_by_another_order(
    db_session: Session, supplier_id: int
) -> None:
    orders = PostgresOrderRepository(db_session)
    first, second = new_order(supplier_id), new_order(supplier_id)
    orders.add(first)
    orders.add(second)
    store = PostgresShipmentStore(db_session)
    store.record(first.id, "TRK-1", {})
    with pytest.raises(TrackingNumberConflictError):
        store.record(second.id, "TRK-1", {})


def test_settling_changes_the_status_once_and_only_once(
    db_session: Session, supplier_id: int
) -> None:
    PostgresOrderRepository(db_session).add(order := new_order(supplier_id))
    store = PostgresShipmentStore(db_session)
    store.record(order.id, "TRK-1", {})
    assert store.settle(order.id, "TRK-1", "CONFIRMED") is True
    assert store.settle(order.id, "TRK-1", "REJECTED") is False  # already settled: no change
    status = db_session.execute(
        text("SELECT status FROM shipments WHERE tracking_no = 'TRK-1'")
    ).scalar_one()
    assert status == "CONFIRMED"


def test_settling_an_unknown_shipment_is_an_error(db_session: Session, supplier_id: int) -> None:
    PostgresOrderRepository(db_session).add(order := new_order(supplier_id))
    with pytest.raises(ShipmentNotFoundError):
        PostgresShipmentStore(db_session).settle(order.id, "NOPE", "CONFIRMED")


# ---- users -----------------------------------------------------------------------------
def test_a_user_round_trips_and_email_lookup_works(db_session: Session, supplier_id: int) -> None:
    repo = PostgresUserRepository(db_session)
    user = User(
        email="ann@example.com", password_hash="h", role=Role.SUPPLIER, supplier_id=supplier_id
    )
    repo.add(user)
    assert repo.get_by_email("ann@example.com") == user
    assert repo.get_by_email("nobody@example.com") is None


def test_a_second_account_with_the_same_email_is_refused(db_session: Session) -> None:
    repo = PostgresUserRepository(db_session)
    repo.add(User(email="ann@example.com", password_hash="h", role=Role.BUYER))
    with pytest.raises(DuplicateEmailError):
        repo.add(User(email="ann@example.com", password_hash="other", role=Role.ADMIN))


def test_the_database_itself_rejects_an_uppercase_email(db_session: Session) -> None:
    """The domain model would allow it; the CHECK constraint is the last line of defence."""
    with pytest.raises(IntegrityError):
        PostgresUserRepository(db_session).add(
            User(email="Ann@Example.com", password_hash="h", role=Role.BUYER)
        )


# ---- documents -------------------------------------------------------------------------
def test_a_document_is_found_only_through_its_own_order(
    db_session: Session, supplier_id: int
) -> None:
    orders = PostgresOrderRepository(db_session)
    mine, other = new_order(supplier_id), new_order(supplier_id)
    orders.add(mine)
    orders.add(other)
    users = PostgresUserRepository(db_session)
    uploader = User(email="b@example.com", password_hash="h", role=Role.BUYER)
    users.add(uploader)
    docs = PostgresDocumentRepository(db_session)
    doc = Document(
        order_id=mine.id,
        uploaded_by=uploader.id,
        filename="inv.pdf",
        content_type="application/pdf",
    )
    docs.add(doc)
    found = docs.get(mine.id, doc.id)
    assert found is not None
    assert found.filename == "inv.pdf"
    assert docs.get(other.id, doc.id) is None  # right document id, wrong order: nothing


def test_a_document_for_a_missing_order_is_refused_by_the_database(db_session: Session) -> None:
    users = PostgresUserRepository(db_session)
    uploader = User(email="b@example.com", password_hash="h", role=Role.BUYER)
    users.add(uploader)
    doc = Document(
        order_id=uuid.uuid4(), uploaded_by=uploader.id, filename="x.pdf", content_type="a/b"
    )
    with pytest.raises(IntegrityError):
        PostgresDocumentRepository(db_session).add(doc)


def test_listing_shows_only_the_shipments_of_that_order_with_their_status(
    db_session: Session, supplier_id: int
) -> None:
    orders = PostgresOrderRepository(db_session)
    mine, other = new_order(supplier_id), new_order(supplier_id)
    orders.add(mine)
    orders.add(other)
    store = PostgresShipmentStore(db_session)
    store.record(mine.id, "TRK-1", {})
    store.record(mine.id, "TRK-2", {})
    store.record(other.id, "TRK-9", {})
    store.settle(mine.id, "TRK-1", "CONFIRMED")
    listed = store.list_for_order(mine.id)
    assert [(s.tracking_no, s.status) for s in listed] == [
        ("TRK-1", "CONFIRMED"),
        ("TRK-2", "RECEIVED"),
    ]


def test_listing_documents_shows_only_that_orders_documents(
    db_session: Session, supplier_id: int
) -> None:
    orders = PostgresOrderRepository(db_session)
    mine, other = new_order(supplier_id), new_order(supplier_id)
    orders.add(mine)
    orders.add(other)
    uploader = User(email="c@example.com", password_hash="h", role=Role.BUYER)
    PostgresUserRepository(db_session).add(uploader)
    docs = PostgresDocumentRepository(db_session)
    for order, name in ((mine, "a.pdf"), (mine, "b.pdf"), (other, "z.pdf")):
        docs.add(
            Document(
                order_id=order.id,
                uploaded_by=uploader.id,
                filename=name,
                content_type="application/pdf",
            )
        )
    # (inside one test transaction now() is the same instant for every row, so compare as a set)
    assert {d.filename for d in docs.list_for_order(mine.id)} == {"a.pdf", "b.pdf"}
