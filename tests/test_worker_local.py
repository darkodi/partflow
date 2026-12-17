"""The local poller against moto SQS: successes are deleted, failures come back."""

from typing import Any

import boto3
import pytest

from app.queue.shipments import create_shipment_queues
from app.worker import local

pytestmark = pytest.mark.usefixtures("fake_aws")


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
