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
import os
import uuid
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:  # type-only imports: the stubs are a dev dependency
    from mypy_boto3_sqs.client import SQSClient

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


def get_sqs() -> "SQSClient":
    """An SQS connection configured only by environment variables (like get_dynamodb)."""
    config = Config(
        connect_timeout=2, read_timeout=2, retries={"max_attempts": 2, "mode": "standard"}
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


def send_notice(sqs: "SQSClient", queue_url: str, notice: ShipmentNotice) -> str:
    """Put one notice on the queue. Returns the SQS message id."""
    return sqs.send_message(QueueUrl=queue_url, MessageBody=notice.model_dump_json())["MessageId"]
