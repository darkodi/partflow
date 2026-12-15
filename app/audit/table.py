"""The DynamoDB audit-log table: its keys, and how to create it.

DynamoDB is designed from the QUESTIONS you will ask, not from the shape of the data.
Ours:
  1. "Everything that happened to order X, in time order."  -> table keys
  2. "Everything user Y did, in time order."                -> a second index (GSI)

     table             order_id (partition key)  ts (sort key)   actor   action   details
     index by_actor    actor    (partition key)  ts (sort key)   (same items, regrouped)
"""

import os
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

if TYPE_CHECKING:  # type-only imports: the stubs are a dev dependency
    from mypy_boto3_dynamodb.service_resource import DynamoDBServiceResource, Table

DEFAULT_TABLE_NAME = "partflow-audit"
ACTOR_INDEX = "by_actor"


def table_name() -> str:
    return os.environ.get("AUDIT_TABLE", DEFAULT_TABLE_NAME)


def get_dynamodb() -> "DynamoDBServiceResource":
    """A DynamoDB connection configured only by environment variables.

    boto3 reads AWS_ENDPOINT_URL (point it at LocalStack), AWS_REGION and the credentials by
    itself. So the same code runs against LocalStack on your laptop and against real AWS.
    """
    # Short timeouts and one retry: boto3's defaults (60 s, several retries) would let a dead
    # network hang the request that is only trying to write an audit event.
    config = Config(
        connect_timeout=2, read_timeout=2, retries={"max_attempts": 2, "mode": "standard"}
    )
    return boto3.resource("dynamodb", config=config)


def create_audit_table(dynamodb: "DynamoDBServiceResource", name: str) -> "Table":
    """Create the table and its index. Safe to run twice: an existing table is left alone."""
    try:
        table = dynamodb.create_table(
            TableName=name,
            KeySchema=[
                {"AttributeName": "order_id", "KeyType": "HASH"},  # partition key
                {"AttributeName": "ts", "KeyType": "RANGE"},  # sort key
            ],
            # Only attributes used in a key are declared. Every other attribute is free-form.
            AttributeDefinitions=[
                {"AttributeName": "order_id", "AttributeType": "S"},
                {"AttributeName": "ts", "AttributeType": "S"},
                {"AttributeName": "actor", "AttributeType": "S"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": ACTOR_INDEX,
                    "KeySchema": [
                        {"AttributeName": "actor", "KeyType": "HASH"},
                        {"AttributeName": "ts", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},  # the index keeps a full copy
                }
            ],
            # Pay per request: no capacity to plan, and an idle table costs nothing.
            BillingMode="PAY_PER_REQUEST",
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ResourceInUseException":
            return dynamodb.Table(name)
        raise
    table.wait_until_exists()
    return table
