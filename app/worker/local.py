"""Run the worker on your laptop: poll the queue and feed batches to the handler.

This stands in for what AWS does for a Lambda ("event source mapping"): receive messages,
call the function, delete the ones that succeeded, leave the failed ones to come back.
"""

import logging
from typing import TYPE_CHECKING

from app.worker.shipments import handler

if TYPE_CHECKING:
    from mypy_boto3_sqs.client import SQSClient

logger = logging.getLogger(__name__)


def poll_once(sqs: "SQSClient", queue_url: str, wait_seconds: int = 5) -> int:
    """Receive one batch, run the handler, delete the successes. Returns the batch size."""
    response = sqs.receive_message(
        QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=wait_seconds
    )
    messages = response.get("Messages", [])
    if not messages:
        return 0
    event = {"Records": [{"messageId": m["MessageId"], "body": m["Body"]} for m in messages]}
    result = handler(event, None)
    failed = {f["itemIdentifier"] for f in result["batchItemFailures"]}
    for message in messages:
        if message["MessageId"] not in failed:
            sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
    return len(messages)
