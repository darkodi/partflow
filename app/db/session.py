"""Database connection: engine (with pool) and one session per request."""

import os
from collections.abc import Generator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def get_database_url() -> str:
    """Read the URL from the environment. Never hard-code it: it contains the password."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set (see .env.example)")
    return url


def build_engine(url: str) -> Engine:
    """Create the engine. This does NOT connect yet: connections are made on first use."""
    return create_engine(
        url,
        # Error messages normally include the row's values ("[parameters: ('ann@x.com', ...)]").
        # That would put emails and password hashes into logs, so leave them out.
        hide_parameters=True,
        # Pool = a few connections kept open and lent out, because opening one is slow
        # (TCP + auth, several ms). 5 kept + up to 10 extra under load = 15 max per process.
        pool_size=5,
        max_overflow=10,
        # If all 15 are busy, a request waits up to 10 s, then fails (instead of hanging).
        pool_timeout=10,
        # Before lending a connection, send a tiny "ping". If the DB restarted or a firewall
        # dropped the connection, it is replaced silently instead of failing a user request.
        pool_pre_ping=True,
        # Close connections older than 30 min (proxies and firewalls kill idle ones).
        pool_recycle=1800,
    )


@lru_cache
def get_engine() -> Engine:
    """One engine (and one pool) per process, created on first use."""
    return build_engine(get_database_url())


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    # expire_on_commit=False: after commit, objects keep their values, so we can still
    # build the response without an extra SELECT.
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Generator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards.

    Closing returns the connection to the pool (it does not disconnect).
    Any uncommitted work is rolled back, so a crash never leaves half-saved data.
    """
    with get_session_factory()() as session:
        yield session


DbSession = Annotated[Session, Depends(get_session)]
