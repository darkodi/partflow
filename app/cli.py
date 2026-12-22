"""Admin commands. Examples:
    uv run python -m app.cli create-supplier --name "Acme Cells"
    uv run python -m app.cli create-user --email a@b.com --role buyer

There is no public sign-up endpoint on purpose: accounts are created by an operator.
The password is typed at a prompt, so it never lands in shell history or process lists.
"""

import argparse
import getpass
import os
import sys
import time

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.audit.table import create_audit_table, get_dynamodb, table_name
from app.auth.models import Role, User
from app.auth.security import hash_password
from app.core.logging import configure_logging
from app.db.models import SupplierRow
from app.db.session import get_session_factory
from app.outbox import relay_once
from app.queue.shipments import (
    QueueUnavailableError,
    SqsNoticeQueue,
    create_shipment_queues,
    find_shipment_queue,
    get_sqs,
    queue_name,
)
from app.repositories.postgres_users import PostgresUserRepository
from app.repositories.users import DuplicateEmailError
from app.storage.documents import bucket_name, create_documents_bucket, get_s3
from app.worker.local import poll_once

MIN_PASSWORD_LENGTH = 12
# The worker long-polls: SQS holds the request open up to this long waiting for a message.
WORKER_POLL_SECONDS = 5
# The client must wait longer than the poll, or an empty queue looks like a timeout error.
WORKER_READ_TIMEOUT = WORKER_POLL_SECONDS + 10
# The relay checks the outbox this often when it is empty.
RELAY_IDLE_SECONDS = 2


def create_user(args: argparse.Namespace) -> int:
    password = getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.", file=sys.stderr)
        return 1
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match.", file=sys.stderr)
        return 1
    try:
        user = User(
            email=args.email.strip().lower(),
            password_hash=hash_password(password),
            role=Role(args.role),
            supplier_id=args.supplier_id,
        )
    except ValidationError:
        print("Invalid user: supplier users need --supplier-id; others must not.", file=sys.stderr)
        return 1
    with get_session_factory()() as session:
        try:
            PostgresUserRepository(session).add(user)
        except DuplicateEmailError:
            print("A user with this email already exists.", file=sys.stderr)
            return 1
        except IntegrityError:
            print("The database rejected the user (does the supplier exist?).", file=sys.stderr)
            return 1
    print(f"Created {user.role} user {user.id}")
    return 0


def create_supplier(args: argparse.Namespace) -> int:
    with get_session_factory()() as session:
        row = SupplierRow(name=args.name.strip())
        session.add(row)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            print(
                "Could not create the supplier (empty, too long, or already exists).",
                file=sys.stderr,
            )
            return 1
        print(f"Created supplier {row.id}")
    return 0


def init_audit_table(args: argparse.Namespace) -> int:
    endpoint = os.environ.get("AWS_ENDPOINT_URL")
    # Cost and safety guard: without an endpoint, boto3 talks to REAL AWS. Require a clear yes.
    if not endpoint and not args.allow_aws:
        print(
            "AWS_ENDPOINT_URL is not set, so this would create a table in real AWS.\n"
            "For local work set it to the LocalStack address (see .env.example).\n"
            "To really use AWS, pass --allow-aws.",
            file=sys.stderr,
        )
        return 1
    name = table_name()
    create_audit_table(get_dynamodb(), name)
    print(f"Audit table {name!r} is ready at {endpoint or 'AWS'}")
    return 0


def init_queues(args: argparse.Namespace) -> int:
    endpoint = os.environ.get("AWS_ENDPOINT_URL")
    if not endpoint and not args.allow_aws:  # same cost guard as init-audit-table
        print(
            "AWS_ENDPOINT_URL is not set, so this would create queues in real AWS.\n"
            "For local work set it to the LocalStack address (see .env.example).\n"
            "To really use AWS, pass --allow-aws.",
            file=sys.stderr,
        )
        return 1
    name = queue_name()
    create_shipment_queues(get_sqs(), name)
    print(f"Queues {name!r} and '{name}-dlq' are ready at {endpoint or 'AWS'}")
    return 0


def init_bucket(args: argparse.Namespace) -> int:
    endpoint = os.environ.get("AWS_ENDPOINT_URL")
    if not endpoint and not args.allow_aws:  # same cost guard as the other init commands
        print(
            "AWS_ENDPOINT_URL is not set, so this would create a bucket in real AWS.\n"
            "For local work set it to the LocalStack address (see .env.example).\n"
            "To really use AWS, pass --allow-aws.",
            file=sys.stderr,
        )
        return 1
    name = bucket_name()
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
    create_documents_bucket(get_s3(), name, region)
    print(f"Bucket {name!r} is ready at {endpoint or 'AWS'} (private, encrypted, versioned)")
    return 0


def run_worker(args: argparse.Namespace) -> int:
    if not os.environ.get("AWS_ENDPOINT_URL") and not args.allow_aws:
        print(
            "AWS_ENDPOINT_URL is not set: refusing to use real AWS without --allow-aws.",
            file=sys.stderr,
        )
        return 1
    configure_logging()
    sqs = get_sqs(read_timeout=WORKER_READ_TIMEOUT)
    url = create_shipment_queues(sqs, queue_name())
    print(f"Worker listening on {queue_name()!r} (Ctrl+C to stop)")
    try:
        while True:
            handled = poll_once(sqs, url, wait_seconds=0 if args.once else WORKER_POLL_SECONDS)
            if args.once:
                print(f"Handled {handled} message(s)")
                return 0
    except KeyboardInterrupt:
        return 0


def run_relay(args: argparse.Namespace) -> int:
    """Send waiting outbox messages to the queue (the other half of the transactional outbox)."""
    if not os.environ.get("AWS_ENDPOINT_URL") and not args.allow_aws:
        print(
            "AWS_ENDPOINT_URL is not set: refusing to use real AWS without --allow-aws.",
            file=sys.stderr,
        )
        return 1
    configure_logging()
    sqs = get_sqs()
    try:
        queue = SqsNoticeQueue(sqs, find_shipment_queue(sqs, queue_name()))
    except QueueUnavailableError:
        print(
            "The shipment queue could not be reached or found "
            "(is LocalStack up? did you run init-queues?).",
            file=sys.stderr,
        )
        return 1
    print("Outbox relay running (Ctrl+C to stop)")
    try:
        while True:
            with get_session_factory()() as session:
                sent = relay_once(session, queue)
            if args.once:
                print(f"Sent {sent} message(s)")
                return 0
            if sent == 0:
                time.sleep(RELAY_IDLE_SECONDS)
    except KeyboardInterrupt:
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="partflow")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-user", help="create a user (asks for the password)")
    create.add_argument("--email", required=True)
    create.add_argument(
        "--role", required=True, choices=[r.value for r in Role if r is not Role.SYSTEM]
    )
    create.add_argument("--supplier-id", type=int, help="required for role 'supplier'")
    create.set_defaults(handler=create_user)
    supplier = commands.add_parser("create-supplier", help="create a supplier company")
    supplier.add_argument("--name", required=True)
    supplier.set_defaults(handler=create_supplier)
    audit = commands.add_parser("init-audit-table", help="create the DynamoDB audit table")
    audit.add_argument("--allow-aws", action="store_true", help="allow real AWS (costs money)")
    audit.set_defaults(handler=init_audit_table)
    queues = commands.add_parser("init-queues", help="create the SQS shipment queues")
    queues.add_argument("--allow-aws", action="store_true", help="allow real AWS (costs money)")
    queues.set_defaults(handler=init_queues)
    bucket = commands.add_parser("init-bucket", help="create the S3 documents bucket")
    bucket.add_argument("--allow-aws", action="store_true", help="allow real AWS (costs money)")
    bucket.set_defaults(handler=init_bucket)
    worker = commands.add_parser("run-worker", help="process shipment notices from the queue")
    worker.add_argument("--once", action="store_true", help="handle one batch and exit")
    worker.add_argument("--allow-aws", action="store_true", help="allow real AWS (costs money)")
    worker.set_defaults(handler=run_worker)
    relay = commands.add_parser("run-relay", help="send waiting outbox messages to the queue")
    relay.add_argument("--once", action="store_true", help="send one batch and exit")
    relay.add_argument("--allow-aws", action="store_true", help="allow real AWS (costs money)")
    relay.set_defaults(handler=run_relay)
    args = parser.parse_args()
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
