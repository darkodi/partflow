"""The audit table design, checked against moto (an in-memory fake of DynamoDB)."""

from collections.abc import Generator
from typing import TYPE_CHECKING, Any

import boto3
import pytest
from boto3.dynamodb.conditions import Key
from moto import mock_aws

from app.audit.table import ACTOR_INDEX, create_audit_table

if TYPE_CHECKING:
    from mypy_boto3_dynamodb.service_resource import Table


@pytest.fixture(autouse=True)
def fake_aws(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")  # fake, accepted by moto only
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        yield


@pytest.fixture
def table() -> "Table":
    return create_audit_table(boto3.resource("dynamodb"), "audit-test")


def _put(table: "Table", order_id: str, ts: str, actor: str, action: str) -> None:
    table.put_item(Item={"order_id": order_id, "ts": ts, "actor": actor, "action": action})


def test_creating_the_table_twice_is_harmless(table: "Table") -> None:
    again = create_audit_table(boto3.resource("dynamodb"), "audit-test")
    assert again.name == table.name


def test_question_one_history_of_one_order_in_time_order(table: "Table") -> None:
    _put(table, "order-42", "2026-12-15T10:15:00Z", "ann", "ORDER_CONFIRMED")
    _put(table, "order-42", "2026-12-15T10:02:00Z", "ann", "ORDER_CREATED")
    _put(table, "order-77", "2026-12-15T10:30:00Z", "ann", "ORDER_CREATED")
    items = table.query(KeyConditionExpression=Key("order_id").eq("order-42"))["Items"]
    # Written out of order, returned in order. Another order's events never mix in.
    assert [i["action"] for i in items] == ["ORDER_CREATED", "ORDER_CONFIRMED"]


def test_question_two_everything_one_actor_did_via_the_index(table: "Table") -> None:
    _put(table, "order-42", "2026-12-15T10:02:00Z", "ann", "ORDER_CREATED")
    _put(table, "order-42", "2026-12-16T08:30:00Z", "bob", "ORDER_CANCELLED")
    _put(table, "order-77", "2026-12-15T11:00:00Z", "ann", "ORDER_CREATED")
    items = table.query(IndexName=ACTOR_INDEX, KeyConditionExpression=Key("actor").eq("ann"))[
        "Items"
    ]
    assert [(i["order_id"], i["ts"]) for i in items] == [
        ("order-42", "2026-12-15T10:02:00Z"),
        ("order-77", "2026-12-15T11:00:00Z"),
    ]


def test_same_key_overwrites_silently(table: "Table") -> None:
    """Why 4.2 needs a conditional write: a repeated (order_id, ts) replaces the old event."""
    _put(table, "order-42", "2026-12-15T10:02:00Z", "ann", "ORDER_CREATED")
    _put(table, "order-42", "2026-12-15T10:02:00Z", "bob", "ORDER_CANCELLED")
    items = table.query(KeyConditionExpression=Key("order_id").eq("order-42"))["Items"]
    assert len(items) == 1
    assert items[0]["actor"] == "bob"


def test_connection_has_short_timeouts() -> None:
    from app.audit.table import get_dynamodb

    config: Any = get_dynamodb().meta.client.meta.config  # the stubs omit the timeout fields
    assert config.connect_timeout == 2
    assert config.read_timeout == 2
