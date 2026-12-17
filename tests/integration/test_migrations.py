"""The migrations against a real Postgres: do they build what the code expects?"""

import uuid

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import Base

pytestmark = pytest.mark.integration


def test_migrations_build_exactly_the_tables_the_models_describe(engine: Engine) -> None:
    """Catches a model change that has no migration (the 'stale schema' problem)."""
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert diff == []


def test_shipment_status_check_matches_the_code(db_session: Session, supplier_id: int) -> None:
    order_id = uuid.uuid4()
    db_session.execute(
        text("INSERT INTO purchase_orders (id, supplier_id) VALUES (:id, :s)"),
        {"id": order_id, "s": supplier_id},
    )

    def insert(status: str) -> None:
        db_session.execute(
            text(
                "INSERT INTO shipments (id, order_id, tracking_no, status, raw_notice)"
                " VALUES (:id, :o, :t, :st, '{}')"
            ),
            {"id": uuid.uuid4(), "o": order_id, "t": f"T-{status}", "st": status},
        )

    for allowed in ("RECEIVED", "CONFIRMED", "REJECTED"):
        insert(allowed)
    with pytest.raises(IntegrityError):
        insert("DELIVERED")  # the first draft allowed it; migration 0004 removed it
