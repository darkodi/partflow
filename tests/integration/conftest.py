"""Real PostgreSQL for tests, started by testcontainers (needs Docker running).

     session start -> start a throwaway Postgres container -> `alembic upgrade head`
     every test    -> gets a session inside one big transaction, rolled back afterwards

So the tests exercise the real migrations and real constraints, and never leave data behind.
"""

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer

from app.db.models import SupplierRow
from app.db.session import build_engine

ROOT = Path(__file__).parent.parent.parent
POSTGRES_IMAGE = "postgres:16-alpine"  # the same image docker-compose.yml uses


@pytest.fixture(scope="session")
def postgres_url() -> Generator[str]:
    """Start Postgres once for the whole test run and build the tables with the migrations."""
    container = PostgresContainer(POSTGRES_IMAGE, driver="psycopg")
    try:
        container.start()
    except Exception as exc:  # no Docker daemon, image cannot be pulled, ...
        if os.environ.get("CI"):  # a CI run must never silently skip these tests
            raise
        pytest.skip(f"Docker is not available for testcontainers: {type(exc).__name__}")
    try:
        url = container.get_connection_url()
        with pytest.MonkeyPatch.context() as env:
            env.setenv("DATABASE_URL", url)  # migrations/env.py reads it from here
            command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
        yield url
    finally:
        container.stop()


@pytest.fixture(scope="session")
def engine(postgres_url: str) -> Generator[Engine]:
    engine = build_engine(postgres_url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(engine: Engine) -> Generator[Session]:
    """A session whose commits are only "savepoints" inside an outer transaction.

    The repositories call session.commit() and session.rollback() like in production, but
    nothing is really committed: the outer transaction is rolled back after each test.
    """
    with engine.connect() as connection:
        outer = connection.begin()
        session = Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield session
        finally:
            session.close()
            outer.rollback()


@pytest.fixture
def supplier_id(db_session: Session) -> int:
    """One supplier company, because orders and supplier users must point at a real one."""
    supplier = SupplierRow(name="Acme Parts")
    db_session.add(supplier)
    db_session.commit()
    return supplier.id
