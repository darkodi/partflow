"""Things endpoints ask FastAPI to hand them (dependency injection)."""

import logging
import os
from collections.abc import Callable, Generator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.audit.log import AuditLog, DynamoAuditLog, InMemoryAuditLog
from app.audit.table import get_dynamodb, table_name
from app.auth.models import Role, User
from app.auth.security import InvalidTokenError, decode_access_token
from app.cache import cache_ttl, get_cache
from app.db.session import get_session_factory
from app.queue.shipments import (
    InMemoryNoticeQueue,
    NoticeQueue,
    SqsNoticeQueue,
    find_shipment_queue,
    get_sqs,
    queue_name,
)
from app.repositories.cached_orders import CachedOrderRepository
from app.repositories.documents import (
    DocumentRepository,
    InMemoryDocumentRepository,
    PostgresDocumentRepository,
)
from app.repositories.orders import InMemoryOrderRepository, OrderRepository
from app.repositories.postgres_orders import PostgresOrderRepository
from app.repositories.postgres_users import PostgresUserRepository
from app.repositories.shipments import (
    InMemoryShipmentStore,
    PostgresShipmentStore,
    ShipmentStore,
)
from app.repositories.users import InMemoryUserRepository, UserRepository
from app.storage.documents import (
    DocumentStorage,
    InMemoryDocumentStorage,
    S3DocumentStorage,
    bucket_name,
    get_s3,
)

logger = logging.getLogger(__name__)


def get_db_session() -> Generator[Session | None]:
    """One database session per request, shared by everything that request uses.

    STORAGE_BACKEND picks the store: "memory" (default, no session) or "postgres".
    FastAPI calls this once per request even if several dependencies ask for it.
    """
    backend = os.environ.get("STORAGE_BACKEND", "memory")
    if backend == "memory":
        yield None
    elif backend == "postgres":
        with get_session_factory()() as session:
            yield session
    else:
        raise RuntimeError(f"unknown STORAGE_BACKEND {backend!r} (use 'memory' or 'postgres')")


OptionalSession = Annotated[Session | None, Depends(get_db_session)]


@lru_cache
def _memory_orders() -> InMemoryOrderRepository:
    return InMemoryOrderRepository()


@lru_cache
def _memory_users() -> InMemoryUserRepository:
    return InMemoryUserRepository()


def get_order_repository(session: OptionalSession) -> OrderRepository:
    # The endpoints never know which one they got: both follow the same contract.
    if session is None:
        return _memory_orders()  # already in memory: a cache would add nothing
    repo = PostgresOrderRepository(session)
    cache = get_cache()  # None when REDIS_URL is not set
    return repo if cache is None else CachedOrderRepository(repo, cache, cache_ttl())


def get_user_repository(session: OptionalSession) -> UserRepository:
    return _memory_users() if session is None else PostgresUserRepository(session)


@lru_cache
def get_audit_log() -> AuditLog:
    """AUDIT_BACKEND picks the store: "memory" (default) or "dynamodb"."""
    backend = os.environ.get("AUDIT_BACKEND", "memory")
    if backend == "memory":
        return _memory_audit()
    if backend == "dynamodb":
        return DynamoAuditLog(get_dynamodb().Table(table_name()))
    raise RuntimeError(f"unknown AUDIT_BACKEND {backend!r} (use 'memory' or 'dynamodb')")


@lru_cache
def _memory_audit() -> InMemoryAuditLog:
    return InMemoryAuditLog()


@lru_cache
def _memory_shipments() -> InMemoryShipmentStore:
    return InMemoryShipmentStore()


def get_shipment_store(session: OptionalSession) -> ShipmentStore:
    return _memory_shipments() if session is None else PostgresShipmentStore(session)


@lru_cache
def _memory_queue() -> InMemoryNoticeQueue:
    return InMemoryNoticeQueue()


@lru_cache
def get_notice_queue() -> NoticeQueue | None:
    """QUEUE_BACKEND picks the queue: "memory" (default) or "sqs".

    With the Postgres store the API does NOT talk to the queue: it writes an outbox row and the
    relay sends it (see app/outbox.py). So it returns None there, and a queue outage cannot
    affect the API at all.
    """
    if os.environ.get("STORAGE_BACKEND", "memory") == "postgres":
        return None
    backend = os.environ.get("QUEUE_BACKEND", "memory")
    if backend == "memory":
        return _memory_queue()
    if backend == "sqs":
        sqs = get_sqs()
        # Only looks the queue up (least privilege: the API may not create queues).
        # Run `init-queues` first locally; in AWS the CDK stack creates it.
        return SqsNoticeQueue(sqs, find_shipment_queue(sqs, queue_name()))
    raise RuntimeError(f"unknown QUEUE_BACKEND {backend!r} (use 'memory' or 'sqs')")


@lru_cache
def _memory_documents() -> InMemoryDocumentRepository:
    return InMemoryDocumentRepository()


def get_document_repository(session: OptionalSession) -> DocumentRepository:
    return _memory_documents() if session is None else PostgresDocumentRepository(session)


@lru_cache
def _memory_storage() -> InMemoryDocumentStorage:
    return InMemoryDocumentStorage()


@lru_cache
def get_document_storage() -> DocumentStorage:
    """DOCUMENTS_BACKEND picks the file store: "memory" (default) or "s3"."""
    backend = os.environ.get("DOCUMENTS_BACKEND", "memory")
    if backend == "memory":
        return _memory_storage()
    if backend == "s3":
        return S3DocumentStorage(get_s3(), bucket_name())
    raise RuntimeError(f"unknown DOCUMENTS_BACKEND {backend!r} (use 'memory' or 's3')")


# A reusable "type with instructions": endpoints just write `repo: OrderRepo`.
OrderRepo = Annotated[OrderRepository, Depends(get_order_repository)]
UserRepo = Annotated[UserRepository, Depends(get_user_repository)]
Audit = Annotated[AuditLog, Depends(get_audit_log)]
Shipments = Annotated[ShipmentStore, Depends(get_shipment_store)]
Documents = Annotated[DocumentRepository, Depends(get_document_repository)]
Storage = Annotated[DocumentStorage, Depends(get_document_storage)]
NoticeSender = Annotated[NoticeQueue | None, Depends(get_notice_queue)]

# auto_error=False: we answer with our own, uniform 401 instead of FastAPI's default text.
_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    users: UserRepo,
) -> User:
    """Authentication: turn "Authorization: Bearer <token>" into a User, or answer 401.

    Every failure gives the SAME answer, so an attacker learns nothing from the difference.
    """
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        claims = decode_access_token(credentials.credentials)
    except InvalidTokenError:
        raise unauthorized from None
    # The token only proves WHO. We load the user again, so the role and the account's
    # existence are always current: a deleted user or a demoted admin loses access at once,
    # not when the token expires. The price is one cheap lookup (by primary key) per request.
    user = users.get_by_id(claims.sub)
    if user is None:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*allowed: Role) -> Callable[[User], User]:
    """Authorization by role: build a dependency that lets only the listed roles through.

    401 = "I don't know who you are" (get_current_user).  403 = "I know who you are, and
    you may not do this" (here). The order matters: the 401 check always runs first.
    """

    def checker(user: CurrentUser) -> User:
        if user.role not in allowed:
            # Log who was refused (an id, not an email) so abuse attempts can be spotted.
            logger.info("Forbidden user_id=%s role=%s", user.id, user.role)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return user

    return checker


BuyerOrAdmin = Annotated[User, Depends(require_roles(Role.BUYER, Role.ADMIN))]
SupplierOnly = Annotated[User, Depends(require_roles(Role.SUPPLIER))]
AdminOnly = Annotated[User, Depends(require_roles(Role.ADMIN))]
