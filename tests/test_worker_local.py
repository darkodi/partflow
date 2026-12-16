"""The local poller against moto SQS: successes are deleted, failures come back."""

from collections.abc import Generator
from typing import Any

import boto3
import pytest
from moto import mock_aws

from app.queue.shipments import create_shipment_queues
from app.worker import local


@pytest.fixture(autouse=True)
def fake_aws(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        yield


def test_only_the_messages_the_handler_did_not_fail_are_deleted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sqs = boto3.client("sqs")
    url = create_shipment_queues(sqs, "ship")
    for body in ("good", "bad"):
        sqs.send_message(QueueUrl=url, MessageBody=body)

    def fake_handler(event: dict[str, Any], context: object) -> dict[str, Any]:
        failed = [
            {"itemIdentifier": r["messageId"]} for r in event["Records"] if r["body"] == "bad"
        ]
        return {"batchItemFailures": failed}

    monkeypatch.setattr(local, "handler", fake_handler)
    assert local.poll_once(sqs, url, wait_seconds=0) == 2
    # The failed message is still there, but hidden for the visibility timeout (it comes back
    # later for a retry). The good one is gone.
    counts = sqs.get_queue_attributes(
        QueueUrl=url,
        AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"],
    )["Attributes"]
    assert counts["ApproximateNumberOfMessages"] == "0"
    assert counts["ApproximateNumberOfMessagesNotVisible"] == "1"


def test_an_empty_queue_is_handled_quietly() -> None:
    sqs = boto3.client("sqs")
    url = create_shipment_queues(sqs, "ship")
    assert local.poll_once(sqs, url, wait_seconds=0) == 0
