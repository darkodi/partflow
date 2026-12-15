import datetime as dt
from uuid import UUID

from pydantic import BaseModel

from app.audit.log import AuditAction, AuditEvent, Details
from app.auth.models import Role


class AuditEventResponse(BaseModel):
    """One audit event. Ids and facts only: no emails or names."""

    at: dt.datetime
    order_id: UUID
    actor_id: UUID
    actor_role: Role
    action: AuditAction
    details: Details

    @classmethod
    def from_event(cls, event: AuditEvent) -> "AuditEventResponse":
        return cls(
            at=event.at,
            order_id=event.order_id,
            actor_id=event.actor_id,
            actor_role=event.actor_role,
            action=event.action,
            details=event.details,
        )
