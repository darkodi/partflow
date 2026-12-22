"""Database layer tests that need no running database.

Real round-trips against Postgres come with testcontainers in a later session.
"""

import pytest
from sqlalchemy import Table
from sqlalchemy.dialects.postgresql.psycopg import PGDialect_psycopg
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db.models import Base
from app.db.session import build_engine, get_database_url, get_session

DIALECT = PGDialect_psycopg()  # type: ignore[no-untyped-call]
SUPPLIERS: Table = Base.metadata.tables["suppliers"]
ORDERS: Table = Base.metadata.tables["purchase_orders"]
LINES: Table = Base.metadata.tables["order_lines"]


def ddl(table: Table) -> str:
    return str(CreateTable(table).compile(dialect=DIALECT))


def test_tables_exist() -> None:
    assert set(Base.metadata.tables) == {
        "suppliers",
        "purchase_orders",
        "order_lines",
        "shipments",
        "documents",
        "outbox",
        "users",
    }


def test_ddl_uses_the_types_from_schema_sql() -> None:
    orders = ddl(ORDERS)
    assert "id UUID NOT NULL" in orders
    assert "supplier_id BIGINT NOT NULL" in orders
    assert "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in orders
    assert "name TEXT NOT NULL" in ddl(SUPPLIERS)
    assert "GENERATED ALWAYS AS IDENTITY" in ddl(LINES)


def test_database_rejects_bad_data_by_constraint_name() -> None:
    lines = ddl(LINES)
    assert "ON DELETE CASCADE" in lines
    assert "CONSTRAINT ck_order_lines_quantity_range" in lines
    assert "CONSTRAINT ck_order_lines_part_number_valid" in lines
    assert "CONSTRAINT ck_purchase_orders_status_valid" in ddl(ORDERS)


def test_indexes_match_the_design() -> None:
    names = {index.name for table in Base.metadata.tables.values() for index in table.indexes}
    assert names == {
        "ix_purchase_orders_supplier_id",
        "ix_purchase_orders_created_at",
        "ix_order_lines_order_id",
        "ix_shipments_order_id",
        "ix_documents_order_id",
        "ix_outbox_unsent",
    }
    created_at_index = next(i for i in ORDERS.indexes if i.name == "ix_purchase_orders_created_at")
    sql = str(CreateIndex(created_at_index).compile(dialect=DIALECT))
    assert "(created_at, id)" in sql


def test_engine_pool_settings() -> None:
    engine = build_engine("postgresql+psycopg://u:p@localhost/db")  # no connection is made
    pool = engine.pool
    assert pool.size() == 5  # type: ignore[attr-defined]
    assert pool._max_overflow == 10  # type: ignore[attr-defined]
    assert pool._pre_ping is True
    engine.dispose()


def test_missing_database_url_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        get_database_url()


def test_session_dependency_closes_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.db import session as session_module

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/db")
    session_module.get_engine.cache_clear()
    session_module.get_session_factory.cache_clear()
    try:
        gen = get_session()
        db = next(gen)  # no connection yet: sessions connect lazily
        assert db.is_active
        gen.close()  # what FastAPI does after the response is sent
    finally:
        session_module.get_engine.cache_clear()
        session_module.get_session_factory.cache_clear()


def test_storage_backend_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.dependencies import get_db_session

    monkeypatch.delenv("STORAGE_BACKEND", raising=False)
    assert next(get_db_session()) is None  # default: memory, so no database session

    monkeypatch.setenv("STORAGE_BACKEND", "oops")
    with pytest.raises(RuntimeError, match="STORAGE_BACKEND"):
        next(get_db_session())


def test_tracking_no_is_unique_and_notice_is_jsonb() -> None:
    shipments: Table = Base.metadata.tables["shipments"]
    sql = ddl(shipments)
    assert "CONSTRAINT uq_shipments_tracking_no UNIQUE (tracking_no)" in sql
    assert "raw_notice JSONB NOT NULL" in sql
