"""Alembic environment: how migrations find the database and the models."""

from alembic import context
from sqlalchemy import create_engine, pool

from app.db.models import Base
from app.db.session import get_database_url

# `alembic revision --autogenerate` compares this metadata (our models) with the real
# database and writes the difference as a migration.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Offline mode: print the SQL instead of running it (`alembic upgrade head --sql`)."""
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # The URL comes from the DATABASE_URL environment variable, never from alembic.ini,
    # so no password is stored in git. NullPool: a one-shot tool needs no connection pool.
    engine = create_engine(get_database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
