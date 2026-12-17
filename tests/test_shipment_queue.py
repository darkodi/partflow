"""The shipment queue, checked against moto (an in-memory fake of SQS)."""

import json
import uuid
from collections.abc import Generator

import boto3
import pytest
from moto import mock_aws
from pydantic import ValidationError

from app.queue.shipments import (
    MAX_RECEIVES,
    QueueUnavailableError,
    ShipmentNotice,
    create_shipment_queues,
    find_shipment_queue,
    send_notice,
)


@pytest.fixture(autouse=True)
def fake_aws(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")  # fake, accepted by moto only
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        yield


def notice() -> ShipmentNotice:
    return ShipmentNotice(order_id=uuid.uuid4(), tracking_no="TRK-123")


def test_creating_the_queues_twice_is_harmless() -> None:
    sqs = boto3.client("sqs")
    assert create_shipment_queues(sqs, "ship") == create_shipment_queues(sqs, "ship")


def test_finding_the_queue_returns_the_same_url_as_creating_it() -> None:
    sqs = boto3.client("sqs")
    url = create_shipment_queues(sqs, "ship")
    assert find_shipment_queue(sqs, "ship") == url


def test_finding_a_missing_queue_creates_nothing_and_reports_unavailable() -> None:
    sqs = boto3.client("sqs")
    with pytest.raises(QueueUnavailableError):
        find_shipment_queue(sqs, "ship")
    assert "QueueUrls" not in sqs.list_queues()


def test_the_main_queue_redrives_to_the_dead_letter_queue() -> None:
    sqs = boto3.client("sqs")
    url = create_shipment_queues(sqs, "ship")
    attrs = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["RedrivePolicy"])["Attributes"]
    policy = json.loads(attrs["RedrivePolicy"])
    assert policy["deadLetterTargetArn"].endswith(":ship-dlq")
    assert int(policy["maxReceiveCount"]) == MAX_RECEIVES


def test_a_sent_notice_can_be_received_intact() -> None:
    sqs = boto3.client("sqs")
    url = create_shipment_queues(sqs, "ship")
    sent = notice()
    send_notice(sqs, url, sent)
    messages = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=1)["Messages"]
    assert ShipmentNotice.model_validate_json(messages[0]["Body"]) == sent


def test_a_message_that_keeps_failing_ends_up_in_the_dead_letter_queue() -> None:
    sqs = boto3.client("sqs")
    url = create_shipment_queues(sqs, "ship")
    send_notice(sqs, url, notice())
    for _ in range(MAX_RECEIVES):  # received but never deleted = the worker kept failing
        got = sqs.receive_message(QueueUrl=url, VisibilityTimeout=0)
        assert len(got["Messages"]) == 1
    assert "Messages" not in sqs.receive_message(QueueUrl=url, VisibilityTimeout=0)
    dlq = sqs.get_queue_url(QueueName="ship-dlq")["QueueUrl"]
    assert len(sqs.receive_message(QueueUrl=dlq)["Messages"]) == 1


@pytest.mark.parametrize("tracking_no", ["", "x" * 65, "bad number!", "a;b"])
def test_a_bad_tracking_number_is_refused(tracking_no: str) -> None:
    with pytest.raises(ValidationError):
        ShipmentNotice(order_id=uuid.uuid4(), tracking_no=tracking_no)


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(ValidationError):
        ShipmentNotice.model_validate({"order_id": str(uuid.uuid4()), "tracking_no": "A", "x": 1})


def test_sqs_queue_adapter_sends_and_reports_an_outage() -> None:
    from app.queue.shipments import QueueUnavailableError, SqsNoticeQueue

    sqs = boto3.client("sqs")
    url = create_shipment_queues(sqs, "ship")
    sent = notice()
    SqsNoticeQueue(sqs, url).send(sent)
    body = sqs.receive_message(QueueUrl=url)["Messages"][0]["Body"]
    assert ShipmentNotice.model_validate_json(body) == sent
    with pytest.raises(QueueUnavailableError):
        SqsNoticeQueue(sqs, url + "-gone").send(sent)
