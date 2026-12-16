"""The audit log: an append-only record of who did what to which order.

Append-only means we only ever ADD events. Nothing here updates or deletes one.
Events hold ids and small facts ("DRAFT -> CONFIRMED"), never names, emails or other personal data.
"""

import datetime as dt
import logging
from collections.abc import Mapping
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID, uuid4

from boto3.dynamodb.conditions import ConditionBase, Key
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ConfigDict, Field

from app.audit.table import ACTOR_INDEX
from app.auth.models import Role

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import Table

logger = logging.getLogger(__name__)

type Details = dict[str, str | int]


class AuditUnavailableError(Exception):
    """The audit store could not be read. The API answers 503, not a generic 500."""


class AuditAction(StrEnum):
    ORDER_CREATED = "ORDER_CREATED"
    ORDER_CONFIRMED = "ORDER_CONFIRMED"
    ORDER_CANCELLED = "ORDER_CANCELLED"
    SHIPMENT_CONFIRMED = "SHIPMENT_CONFIRMED"
    SHIPMENT_REJECTED = "SHIPMENT_REJECTED"
    # A signed link was handed out. (Whether the file was then really sent is S3's business.)
    DOCUMENT_UPLOAD_ISSUED = "DOCUMENT_UPLOAD_ISSUED"
    DOCUMENT_DOWNLOAD_ISSUED = "DOCUMENT_DOWNLOAD_ISSUED"


class AuditEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID = Field(default_factory=uuid4)
    at: dt.datetime = Field(default_factory=lambda: dt.datetime.now(dt.UTC))
    order_id: UUID
    actor_id: UUID
    actor_role: Role
    action: AuditAction
    details: Details = Field(default_factory=dict)

    @property
    def sort_key(self) -> str:
        """The `ts` value. ISO time sorts correctly as text. The id suffix makes two events in
        the same microsecond different items, so one can never overwrite the other."""
        return f"{self.at.astimezone(dt.UTC):%Y-%m-%dT%H:%M:%S.%fZ}#{self.id.hex[:8]}"


class AuditLog(Protocol):
    def record(self, event: AuditEvent) -> bool:
        """Store an event. True if stored, False if it was already there or could not be saved."""
        ...

    def for_order(self, order_id: UUID, limit: int = 100) -> list[AuditEvent]:
        """Oldest first."""
        ...

    def for_actor(self, actor_id: UUID, limit: int = 100) -> list[AuditEvent]:
        """Newest first."""
        ...


class InMemoryAuditLog:
    """For tests and for STORAGE_BACKEND=memory."""

    def __init__(self) -> None:
        self._events: dict[str, AuditEvent] = {}

    def record(self, event: AuditEvent) -> bool:
        key = f"{event.order_id}|{event.sort_key}"
        if key in self._events:
            return False
        self._events[key] = event
        return True

    def for_order(self, order_id: UUID, limit: int = 100) -> list[AuditEvent]:
        mine = [e for e in self._events.values() if e.order_id == order_id]
        return sorted(mine, key=lambda e: e.sort_key)[:limit]

    def for_actor(self, actor_id: UUID, limit: int = 100) -> list[AuditEvent]:
        mine = [e for e in self._events.values() if e.actor_id == actor_id]
        return sorted(mine, key=lambda e: e.sort_key, reverse=True)[:limit]


def _plain(value: object) -> str | int:
    """DynamoDB returns every number as Decimal. Turn whole numbers back into int."""
    if isinstance(value, Decimal):
        return int(value)
    return str(value)


class DynamoAuditLog:
    def __init__(self, table: "Table") -> None:
        self._table = table

    def record(self, event: AuditEvent) -> bool:
        item = {
            "order_id": str(event.order_id),
            "ts": event.sort_key,
            "actor": str(event.actor_id),
            "actor_role": event.actor_role.value,
            "action": event.action.value,
            "details": event.details,
        }
        try:
            # Conditional write: "only if no item with this key exists yet". Without it,
            # put_item would silently REPLACE an existing event, which an audit log must never do.
            self._table.put_item(Item=item, ConditionExpression="attribute_not_exists(order_id)")
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False  # already recorded: a retry, not an error
            self._log_failure(exc)
            return False
        except BotoCoreError as exc:  # cannot reach DynamoDB at all
            self._log_failure(exc)
            return False
        return True

    @staticmethod
    def _log_failure(exc: Exception) -> None:
        # Fail open: the business action already happened, so a broken audit store must not turn
        # it into a 500. The gap is visible in the logs. Only the error TYPE is logged.
        logger.error("Audit write failed: %s", type(exc).__name__)

    def for_order(self, order_id: UUID, limit: int = 100) -> list[AuditEvent]:
        return self._query(Key("order_id").eq(str(order_id)), None, True, limit)

    def for_actor(self, actor_id: UUID, limit: int = 100) -> list[AuditEvent]:
        return self._query(Key("actor").eq(str(actor_id)), ACTOR_INDEX, False, limit)

    def _query(
        self, condition: ConditionBase, index: str | None, oldest_first: bool, limit: int
    ) -> list[AuditEvent]:
        kwargs: dict[str, Any] = {
            "KeyConditionExpression": condition,
            "ScanIndexForward": oldest_first,
            "Limit": limit,
        }
        if index:
            kwargs["IndexName"] = index
        try:
            response = self._table.query(**kwargs)
        except (ClientError, BotoCoreError) as exc:
            # A read has nothing to fall back on, so say so honestly (503) instead of a 500.
            logger.error("Audit read failed: %s", type(exc).__name__)
            raise AuditUnavailableError from None
        return [self._to_event(i) for i in response["Items"]]

    @staticmethod
    def _to_event(item: Mapping[str, object]) -> AuditEvent:
        ts, _, short_id = str(item["ts"]).partition("#")
        raw_details = item.get("details")
        details = (
            {k: _plain(v) for k, v in raw_details.items()} if isinstance(raw_details, dict) else {}
        )
        return AuditEvent(
            at=dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=dt.UTC),
            order_id=UUID(str(item["order_id"])),
            actor_id=UUID(str(item["actor"])),
            actor_role=Role(str(item["actor_role"])),
            action=AuditAction(str(item["action"])),
            details=details,
        )
