"""PartFlow's AWS resources: shipment queue + dead-letter queue, documents bucket, audit table,
and two least-privilege IAM policies (one for the API, one for the worker).

Postgres (RDS), the API host and the worker Lambda are NOT here yet: they cost money or need
packaging, and this step only defines and reviews the safe building blocks.
"""

import aws_cdk as cdk
from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from constructs import Construct

MAX_RECEIVES = 3  # same numbers as app/queue/shipments.py
VISIBILITY_TIMEOUT = Duration.seconds(30)
ACTOR_INDEX = "by_actor"  # same as app/audit/table.py


class PartFlowStack(cdk.Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs: object) -> None:
        super().__init__(scope, construct_id, **kwargs)  # type: ignore[arg-type]

        # Practice account: `cdk destroy` must remove everything. A real system would RETAIN
        # the table and bucket so a stack delete can never erase business data.
        removal = RemovalPolicy.DESTROY

        # --- Queues -------------------------------------------------------------------
        dlq = sqs.Queue(
            self,
            "ShipmentsDlq",
            queue_name="partflow-shipments-dlq",
            retention_period=Duration.days(14),  # a human has two weeks to look
            encryption=sqs.QueueEncryption.SQS_MANAGED,
            enforce_ssl=True,
            removal_policy=removal,
        )
        queue = sqs.Queue(
            self,
            "ShipmentsQueue",
            queue_name="partflow-shipments",
            visibility_timeout=VISIBILITY_TIMEOUT,
            encryption=sqs.QueueEncryption.SQS_MANAGED,
            enforce_ssl=True,
            dead_letter_queue=sqs.DeadLetterQueue(max_receive_count=MAX_RECEIVES, queue=dlq),
            removal_policy=removal,
        )
        # Any message in the DLQ means a notice failed 3 times: that is worth a human look.
        cw.Alarm(
            self,
            "DlqNotEmpty",
            metric=dlq.metric_approximate_number_of_messages_visible(
                period=Duration.minutes(1), statistic="Maximum"
            ),
            threshold=1,
            evaluation_periods=1,
            comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
        )

        # --- Documents bucket (same five settings as create_documents_bucket) ---------
        # NOT here yet: the CORS rule (locally: DOCUMENTS_CORS_ORIGINS). It must name the real
        # address of the web app, which does not exist until the app is hosted. Until then a
        # browser upload to the deployed bucket would be blocked, by design.
        bucket = s3.Bucket(
            self,
            "DocumentsBucket",  # no fixed name: bucket names are global, CDK adds a unique one
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            versioned=True,
            enforce_ssl=True,
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="expire-old-versions",
                    noncurrent_version_expiration=Duration.days(30),
                    abort_incomplete_multipart_upload_after=Duration.days(7),
                )
            ],
            removal_policy=removal,
            auto_delete_objects=True,  # lets destroy empty the bucket (adds one helper Lambda)
        )

        # --- Audit table (same keys as create_audit_table) ----------------------------
        table = dynamodb.Table(
            self,
            "AuditTable",
            table_name="partflow-audit",
            partition_key=dynamodb.Attribute(name="order_id", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="ts", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True
            ),
            removal_policy=removal,
        )
        table.add_global_secondary_index(
            index_name=ACTOR_INDEX,
            partition_key=dynamodb.Attribute(name="actor", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="ts", type=dynamodb.AttributeType.STRING),
        )

        # --- Least-privilege policies: exactly the calls the code makes ---------------
        # Nothing is attached to an identity yet; whoever runs the API/worker attaches these.
        iam.ManagedPolicy(
            self,
            "ApiPolicy",
            description="PartFlow API: send notices, presign documents, write/read audit events",
            statements=[
                iam.PolicyStatement(
                    actions=["sqs:SendMessage", "sqs:GetQueueUrl"],
                    resources=[queue.queue_arn],
                ),
                # A presigned link carries the signer's rights, so these two actions are
                # exactly what an uploaded/downloaded document can ever do. No delete, no list.
                iam.PolicyStatement(
                    actions=["s3:PutObject", "s3:GetObject"],
                    resources=[bucket.arn_for_objects("*")],
                ),
                iam.PolicyStatement(
                    actions=["dynamodb:PutItem", "dynamodb:Query"],
                    resources=[table.table_arn, f"{table.table_arn}/index/{ACTOR_INDEX}"],
                ),
            ],
        )
        iam.ManagedPolicy(
            self,
            "WorkerPolicy",
            description="PartFlow shipment worker: read and delete notices, write audit events",
            statements=[
                iam.PolicyStatement(
                    actions=[
                        "sqs:ReceiveMessage",
                        "sqs:DeleteMessage",
                        "sqs:GetQueueAttributes",
                        "sqs:ChangeMessageVisibility",
                    ],
                    resources=[queue.queue_arn],
                ),
                iam.PolicyStatement(actions=["dynamodb:PutItem"], resources=[table.table_arn]),
            ],
        )

        cdk.CfnOutput(self, "QueueUrl", value=queue.queue_url)
        cdk.CfnOutput(self, "DocumentsBucketName", value=bucket.bucket_name)
