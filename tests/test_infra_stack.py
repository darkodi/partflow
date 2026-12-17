"""The CDK stack, synthesized in memory (no AWS needed). Guards the security settings."""

import json
import sys
from pathlib import Path

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

sys.path.insert(0, str(Path(__file__).parent.parent / "infra"))
from partflow_stack import PartFlowStack  # noqa: E402


def template() -> Template:
    return Template.from_stack(PartFlowStack(cdk.App(), "Test"))


def test_bucket_is_private_encrypted_versioned() -> None:
    template().has_resource_properties(
        "AWS::S3::Bucket",
        {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            },
            "VersioningConfiguration": {"Status": "Enabled"},
            "BucketEncryption": Match.any_value(),
        },
    )


def test_failed_notices_go_to_the_dead_letter_queue_after_three_tries() -> None:
    template().has_resource_properties(
        "AWS::SQS::Queue",
        {"RedrivePolicy": {"maxReceiveCount": 3, "deadLetterTargetArn": Match.any_value()}},
    )


def test_no_policy_allows_a_wildcard_action_or_resource() -> None:
    policies = template().find_resources("AWS::IAM::ManagedPolicy")
    assert policies
    for policy in policies.values():
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]:
            actions = statement["Action"]
            for action in [actions] if isinstance(actions, str) else actions:
                assert "*" not in action, action
            assert json.dumps(statement["Resource"]).strip('"') != "*"
