"""The documents bucket and the signed links, checked against moto (an in-memory fake of S3)."""

import base64
import json
from collections.abc import Generator
from urllib.parse import parse_qs, unquote, urlparse

import boto3
import pytest
from moto import mock_aws

from app.storage.documents import (
    MAX_DOCUMENT_BYTES,
    DocumentStorageUnavailableError,
    S3DocumentStorage,
    create_documents_bucket,
    get_s3,
)

REGION = "eu-central-1"


@pytest.fixture(autouse=True)
def fake_aws(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")  # fake, accepted by moto only
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    with mock_aws():
        yield


@pytest.fixture
def storage() -> S3DocumentStorage:
    s3 = get_s3()
    create_documents_bucket(s3, "docs", REGION)
    # moto ignores the policy's Condition and denies EVERYTHING, so drop the HTTPS-only policy
    # here. Its content is checked in the bucket test above, and on LocalStack by hand.
    s3.delete_bucket_policy(Bucket="docs")
    return S3DocumentStorage(s3, "docs")


def test_the_bucket_is_private_encrypted_versioned_and_expires_old_versions() -> None:
    s3 = get_s3()
    create_documents_bucket(s3, "docs", REGION)
    create_documents_bucket(s3, "docs", REGION)  # twice is harmless

    block = s3.get_public_access_block(Bucket="docs")["PublicAccessBlockConfiguration"]
    assert all(block.values()) and len(block) == 4
    rules = s3.get_bucket_encryption(Bucket="docs")["ServerSideEncryptionConfiguration"]["Rules"]
    assert rules[0]["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"] == "AES256"
    assert s3.get_bucket_versioning(Bucket="docs")["Status"] == "Enabled"
    [rule] = s3.get_bucket_lifecycle_configuration(Bucket="docs")["Rules"]
    assert rule["NoncurrentVersionExpiration"] == {"NoncurrentDays": 30}
    policy = json.loads(s3.get_bucket_policy(Bucket="docs")["Policy"])
    assert policy["Statement"][0]["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}


def test_the_signed_upload_form_carries_the_limits_s3_will_enforce(
    storage: S3DocumentStorage,
) -> None:
    upload = storage.presign_upload("orders/o/d", "application/pdf")
    assert upload.fields["key"] == "orders/o/d"
    policy = json.loads(base64.b64decode(upload.fields["policy"]))
    conditions = policy["conditions"]
    assert ["content-length-range", 1, MAX_DOCUMENT_BYTES] in conditions
    assert {"Content-Type": "application/pdf"} in conditions
    assert {"key": "orders/o/d"} in conditions  # the key is fixed: no uploading elsewhere


def test_exists_is_false_until_the_file_is_uploaded(storage: S3DocumentStorage) -> None:
    assert storage.exists("orders/o/d") is False
    get_s3().put_object(Bucket="docs", Key="orders/o/d", Body=b"%PDF")
    assert storage.exists("orders/o/d") is True


def test_the_download_link_saves_the_file_and_expires_quickly(storage: S3DocumentStorage) -> None:
    url = storage.presign_download("orders/o/d", "inv oice é.pdf", "application/pdf")
    query = parse_qs(urlparse(url).query)
    assert query["X-Amz-Expires"] == ["60"]
    disposition = unquote(query["response-content-disposition"][0])
    assert disposition == "attachment; filename*=UTF-8''inv oice é.pdf"
    assert query["response-content-type"] == ["application/pdf"]


def test_a_hostile_filename_cannot_break_out_of_the_header(storage: S3DocumentStorage) -> None:
    url = storage.presign_download("k", 'x"\r\nSet-Cookie: a=b', "text/csv")
    disposition = parse_qs(urlparse(url).query)["response-content-disposition"][0]
    assert "\r" not in disposition and "\n" not in disposition
    assert '"' not in disposition


def test_a_storage_outage_is_reported_not_leaked() -> None:
    s3 = boto3.client("s3", endpoint_url="http://127.0.0.1:9")
    broken = S3DocumentStorage(s3, "docs")
    with pytest.raises(DocumentStorageUnavailableError):
        broken.exists("k")
