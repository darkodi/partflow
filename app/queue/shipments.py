"""The shipment-notice queue (Amazon SQS): how a notice travels from the API to a worker.

     API  --send-->  [ partflow-shipments ]  --receive-->  worker (Lambda, Module 7.3)
                            |  received too many times without success
                            v
                     [ partflow-shipments-dlq ]   the "dead-letter queue": parked for a human

Why a queue? The API answers "got it" in milliseconds (202) and the slow work happens later.
If the worker is down or crashes, messages wait safely instead of being lost.
SQS delivers AT LEAST ONCE: the same message can arrive twice, so the worker must be idempotent.
"""

import json
import logging
import os
import uuid
from typing import TYPE_CHECKING, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:  # type-only imports: the stubs are a dev dependency
    from mypy_boto3_sqs.client import SQSClient

logger = logging.getLogger(__name__)

DEFAULT_QUEUE_NAME = "partflow-shipments"
MAX_RECEIVES = 3  # after 3 failed attempts a message moves to the dead-letter queue
VISIBILITY_TIMEOUT = 30  # seconds a received message is hidden from other workers


class ShipmentNotice(BaseModel):
    """What travels in the message. Ids and a tracking number only: no personal data."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    order_id: uuid.UUID
    tracking_no: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


def queue_name() -> str:
    return os.environ.get("SHIPMENT_QUEUE", DEFAULT_QUEUE_NAME)


def get_sqs(read_timeout: int = 2) -> "SQSClient":
    """An SQS connection configured only by environment variables (like get_dynamodb).

    The API wants short timeouts: a request must not hang on a slow queue. A worker that
    long-polls is the exception: it asks SQS to WAIT for a message, so its read timeout must be
    longer than that wait, or every empty poll would look like a failure.
    """
    config = Config(
        connect_timeout=2,
        read_timeout=read_timeout,
        retries={"max_attempts": 2, "mode": "standard"},
    )
    return boto3.client("sqs", config=config)


def create_shipment_queues(sqs: "SQSClient", name: str) -> str:
    """Create the dead-letter queue, then the main queue pointing at it. Returns the main URL.

    Safe to run twice: SQS returns the existing queue when the settings are identical.
    """
    dlq_url = sqs.create_queue(QueueName=f"{name}-dlq")["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])["Attributes"][
        "QueueArn"
    ]
    redrive = {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(MAX_RECEIVES)}
    return sqs.create_queue(
        QueueName=name,
        Attributes={
            "VisibilityTimeout": str(VISIBILITY_TIMEOUT),
            "RedrivePolicy": json.dumps(redrive),
        },
    )["QueueUrl"]


def find_shipment_queue(sqs: "SQSClient", name: str) -> str:
    """Look up the main queue's URL. Unlike create_shipment_queues it never creates anything.

    The running API uses this one, so its IAM policy needs only sqs:GetQueueUrl, not
    sqs:CreateQueue. The queue is created beforehand: `init-queues` locally, CDK in AWS.
    """
    try:
        return sqs.get_queue_url(QueueName=name)["QueueUrl"]
    except (BotoCoreError, ClientError) as exc:
        logger.error("Queue lookup failed: %s", type(exc).__name__)
        raise QueueUnavailableError from None


def send_notice(sqs: "SQSClient", queue_url: str, notice: ShipmentNotice) -> str:
    """Put one notice on the queue. Returns the SQS message id."""
    return sqs.send_message(QueueUrl=queue_url, MessageBody=notice.model_dump_json())["MessageId"]


class QueueUnavailableError(Exception):
    """The queue could not be reached. The caller may retry."""


class NoticeQueue(Protocol):
    """What the endpoint needs from a queue: send one notice."""

    def send(self, notice: ShipmentNotice) -> None: ...


class InMemoryNoticeQueue:
    """For tests and for running without AWS: keeps the notices in a list."""

    def __init__(self) -> None:
        self.sent: list[ShipmentNotice] = []

    def send(self, notice: ShipmentNotice) -> None:
        self.sent.append(notice)


class SqsNoticeQueue:
    def __init__(self, sqs: "SQSClient", queue_url: str) -> None:
        self._sqs = sqs
        self._queue_url = queue_url

    def send(self, notice: ShipmentNotice) -> None:
        try:
            send_notice(self._sqs, self._queue_url, notice)
        except (BotoCoreError, ClientError) as exc:
            # Log the type only: error messages can carry endpoints and request details.
            logger.error("Queue send failed: %s", type(exc).__name__)
            raise QueueUnavailableError from None
