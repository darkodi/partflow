"""AuditLog behaviour. The same checks run on the in-memory log and on DynamoDB (moto)."""

import datetime as dt
from collections.abc import Generator
from uuid import UUID, uuid4

import boto3
import pytest
from moto import mock_aws

from app.audit.log import AuditAction, AuditEvent, AuditLog, DynamoAuditLog, InMemoryAuditLog
from app.audit.table import create_audit_table
from app.auth.models import Role

T0 = dt.datetime(2026, 12, 15, 10, 0, tzinfo=dt.UTC)


@pytest.fixture(autouse=True)
def fake_aws(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        yield


@pytest.fixture(params=["memory", "dynamodb"])
def log(request: pytest.FixtureRequest) -> AuditLog:
    if request.param == "memory":
        return InMemoryAuditLog()
    return DynamoAuditLog(create_audit_table(boto3.resource("dynamodb"), "audit-test"))


def event(
    order_id: UUID,
    actor_id: UUID,
    minutes: int = 0,
    action: AuditAction = AuditAction.ORDER_CREATED,
    **details: str | int,
) -> AuditEvent:
    return AuditEvent(
        at=T0 + dt.timedelta(minutes=minutes),
        order_id=order_id,
        actor_id=actor_id,
        actor_role=Role.BUYER,
        action=action,
        details=details,
    )


def test_history_of_one_order_is_oldest_first_and_isolated(log: AuditLog) -> None:
    order, other, ann = uuid4(), uuid4(), uuid4()
    log.record(event(order, ann, 5, AuditAction.ORDER_CONFIRMED))
    log.record(event(order, ann, 0))
    log.record(event(other, ann, 1))
    assert [e.action for e in log.for_order(order)] == [
        AuditAction.ORDER_CREATED,
        AuditAction.ORDER_CONFIRMED,
    ]


def test_history_of_one_actor_is_newest_first(log: AuditLog) -> None:
    ann, bob = uuid4(), uuid4()
    first, second = uuid4(), uuid4()
    log.record(event(first, ann, 0))
    log.record(event(second, ann, 9))
    log.record(event(first, bob, 3))
    assert [e.order_id for e in log.for_actor(ann)] == [second, first]


def test_details_survive_the_round_trip(log: AuditLog) -> None:
    order, ann = uuid4(), uuid4()
    log.record(event(order, ann, supplier_id=7, note="x"))
    (stored,) = log.for_order(order)
    assert stored.details == {"supplier_id": 7, "note": "x"}  # a real int again, not Decimal
    assert stored.at == T0
    assert stored.actor_role is Role.BUYER


def test_two_events_in_the_same_instant_both_survive(log: AuditLog) -> None:
    order, ann = uuid4(), uuid4()
    assert log.record(event(order, ann, 0))
    assert log.record(event(order, ann, 0, AuditAction.ORDER_CONFIRMED))
    assert len(log.for_order(order)) == 2  # in 4.1 these would have replaced each other


def test_recording_the_same_event_twice_keeps_one(log: AuditLog) -> None:
    order, ann = uuid4(), uuid4()
    e = event(order, ann)
    assert log.record(e) is True
    assert log.record(e) is False  # a retry is not an error and not a duplicate
    assert len(log.for_order(order)) == 1


def test_limit_is_respected(log: AuditLog) -> None:
    order, ann = uuid4(), uuid4()
    for minute in range(5):
        log.record(event(order, ann, minute))
    assert len(log.for_order(order, limit=2)) == 2


def test_a_missing_table_does_not_break_the_caller(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = DynamoAuditLog(boto3.resource("dynamodb").Table("does-not-exist"))
    assert broken.record(event(uuid4(), uuid4())) is False  # no exception
    assert "Audit write failed: ResourceNotFoundException" in caplog.text  # type only


def test_reading_a_missing_table_raises_unavailable() -> None:
    from app.audit.log import AuditUnavailableError

    broken = DynamoAuditLog(boto3.resource("dynamodb").Table("does-not-exist"))
    with pytest.raises(AuditUnavailableError):
        broken.for_order(uuid4())
    with pytest.raises(AuditUnavailableError):
        broken.for_actor(uuid4())
