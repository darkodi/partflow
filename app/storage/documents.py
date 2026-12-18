"""Supplier documents in S3: the bucket, and short-lived links to upload and download.

The file bytes NEVER pass through our API. The API only hands out signed links:

   supplier --1. "I want to upload invoice.pdf"--> API  (checks who you are, picks the key)
   supplier <--2. signed upload form (5 min)------ API
   supplier --3. the file itself----------------> S3   (S3 checks the signature and limits)

Why: no big uploads tying up our servers, and no storage credentials ever leave the API.
The signature is a promise made by us: "this exact key, this type, up to this size, until
this time". S3 enforces it, so a leaked link is only good for that one thing, briefly.
"""

import json
import logging
import os
from typing import TYPE_CHECKING, Protocol
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel

if TYPE_CHECKING:  # type-only imports: the stubs are a dev dependency
    from mypy_boto3_s3.client import S3Client

logger = logging.getLogger(__name__)

DEFAULT_BUCKET = "partflow-documents"
DEFAULT_CORS_ORIGIN = "http://localhost:5173"
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024  # 10 MiB, enforced by S3 itself
UPLOAD_EXPIRES_SECONDS = 300
DOWNLOAD_EXPIRES_SECONDS = 60
ALLOWED_CONTENT_TYPES = ("application/pdf", "image/png", "image/jpeg", "text/csv")


class DocumentStorageUnavailableError(Exception):
    """S3 could not be reached. The API answers 503."""


class PresignedUpload(BaseModel):
    url: str
    fields: dict[str, str]  # must be sent as form fields, and the file field comes LAST


class DocumentStorage(Protocol):
    def presign_upload(self, key: str, content_type: str) -> PresignedUpload: ...

    def presign_download(self, key: str, filename: str, content_type: str) -> str: ...

    def exists(self, key: str) -> bool: ...


def bucket_name() -> str:
    return os.environ.get("DOCUMENTS_BUCKET", DEFAULT_BUCKET)


def cors_origins() -> list[str]:
    """Which websites may upload straight to the bucket (DOCUMENTS_CORS_ORIGINS, comma separated).

    Browsers block a page from posting to another address unless that address says "this
    origin is allowed". The bucket says it with a CORS rule. Never "*": any site could then
    use a leaked upload form. The default is the local dev web app.
    """
    raw = os.environ.get("DOCUMENTS_CORS_ORIGINS", DEFAULT_CORS_ORIGIN)
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    for origin in origins:
        if not origin.startswith(("http://", "https://")) or "*" in origin:
            raise ValueError(f"DOCUMENTS_CORS_ORIGINS: {origin!r} is not an exact http(s) origin")
    if not origins:
        raise ValueError("DOCUMENTS_CORS_ORIGINS is empty")
    return origins


def get_s3() -> "S3Client":
    """An S3 connection configured only by environment variables (like the other AWS clients).

    s3v4 is the current signing scheme. Region and credentials come from the environment.
    """
    config = Config(
        signature_version="s3v4",
        connect_timeout=2,
        read_timeout=2,
        retries={"max_attempts": 2, "mode": "standard"},
    )
    return boto3.client("s3", config=config)


def create_documents_bucket(s3: "S3Client", name: str, region: str) -> None:
    """Create the bucket with every safety setting on. Safe to run twice."""
    try:
        if region == "us-east-1":  # the one region that must NOT be named
            s3.create_bucket(Bucket=name)
        else:
            # The stubs list only today's regions as literals; AWS decides what is valid.
            s3.create_bucket(
                Bucket=name,
                CreateBucketConfiguration={"LocationConstraint": region},  # type: ignore[typeddict-item]
            )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
            raise

    # 1. Private: no ACL or policy can ever make an object public.
    s3.put_public_access_block(
        Bucket=name,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )
    # 2. Encrypted at rest with S3-managed keys (free). KMS is the upgrade if you need key audit.
    s3.put_bucket_encryption(
        Bucket=name,
        ServerSideEncryptionConfiguration={
            "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
        },
    )
    # 3. Versioned: overwriting or deleting keeps the old copy, so nothing is lost by mistake.
    s3.put_bucket_versioning(Bucket=name, VersioningConfiguration={"Status": "Enabled"})
    # 4. Lifecycle: old versions and abandoned half-uploads do not pile up (and cost) forever.
    s3.put_bucket_lifecycle_configuration(
        Bucket=name,
        LifecycleConfiguration={
            "Rules": [
                {
                    "ID": "expire-old-versions",
                    "Status": "Enabled",
                    "Filter": {"Prefix": ""},
                    "NoncurrentVersionExpiration": {"NoncurrentDays": 30},
                    "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 7},
                }
            ]
        },
    )
    # 5. CORS: only our web app's origin may POST the upload form from a browser. (Downloads are
    #    plain navigations, which CORS does not apply to.)
    s3.put_bucket_cors(
        Bucket=name,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedOrigins": cors_origins(),
                    "AllowedMethods": ["POST"],
                    "AllowedHeaders": ["*"],
                    "MaxAgeSeconds": 3000,
                }
            ]
        },
    )
    # 6. Encrypted in transit: refuse any request that is not HTTPS.
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "DenyInsecureTransport",
                "Effect": "Deny",
                "Principal": "*",
                "Action": "s3:*",
                "Resource": [f"arn:aws:s3:::{name}", f"arn:aws:s3:::{name}/*"],
                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
            }
        ],
    }
    s3.put_bucket_policy(Bucket=name, Policy=json.dumps(policy))


class S3DocumentStorage:
    def __init__(self, s3: "S3Client", bucket: str) -> None:
        self._s3 = s3
        self._bucket = bucket

    def presign_upload(self, key: str, content_type: str) -> PresignedUpload:
        # A presigned POST (not PUT) because it can carry CONDITIONS that S3 enforces: a size
        # range and an exact content type. A presigned PUT cannot limit the size.
        signed = self._s3.generate_presigned_post(
            self._bucket,
            key,
            Fields={"Content-Type": content_type},
            Conditions=[
                {"Content-Type": content_type},
                ["content-length-range", 1, MAX_DOCUMENT_BYTES],
            ],
            ExpiresIn=UPLOAD_EXPIRES_SECONDS,
        )
        return PresignedUpload(url=signed["url"], fields=signed["fields"])

    def presign_download(self, key: str, filename: str, content_type: str) -> str:
        # "attachment" makes the browser save the file instead of showing it, so an uploaded
        # file can never run as a web page on our domain. The name is percent-encoded.
        disposition = f"attachment; filename*=UTF-8''{quote(filename, safe='')}"
        return self._s3.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self._bucket,
                "Key": key,
                "ResponseContentDisposition": disposition,
                "ResponseContentType": content_type,
            },
            ExpiresIn=DOWNLOAD_EXPIRES_SECONDS,
        )

    def exists(self, key: str) -> bool:
        try:
            self._s3.head_object(Bucket=self._bucket, Key=key)
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"404", "NoSuchKey", "NotFound"}:
                return False
            logger.error("Storage check failed: %s", type(exc).__name__)
            raise DocumentStorageUnavailableError from None
        except BotoCoreError as exc:
            logger.error("Storage check failed: %s", type(exc).__name__)
            raise DocumentStorageUnavailableError from None
        return True


class InMemoryDocumentStorage:
    """For tests and for running without AWS. Links are fake; `uploaded` plays the bucket."""

    def __init__(self) -> None:
        self.uploaded: set[str] = set()

    def presign_upload(self, key: str, content_type: str) -> PresignedUpload:
        return PresignedUpload(url="memory://upload", fields={"key": key})

    def presign_download(self, key: str, filename: str, content_type: str) -> str:
        return f"memory://download/{key}"

    def exists(self, key: str) -> bool:
        return key in self.uploaded
