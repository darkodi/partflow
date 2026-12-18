import datetime as dt
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.storage.documents import (
    DOWNLOAD_EXPIRES_SECONDS,
    MAX_DOCUMENT_BYTES,
    UPLOAD_EXPIRES_SECONDS,
    PresignedUpload,
)


class DocumentRequest(BaseModel):
    """What a supplier says about the file they are about to upload."""

    model_config = ConfigDict(extra="forbid")

    # No slashes, backslashes or control characters. It is only a label, but keep it clean.
    filename: str = Field(min_length=1, max_length=255, pattern=r"^[^/\\\x00-\x1f\x7f]+$")
    content_type: Literal["application/pdf", "image/png", "image/jpeg", "text/csv"]


class UploadGrant(BaseModel):
    """Everything the client needs to upload straight to S3."""

    document_id: UUID
    upload: PresignedUpload
    max_bytes: int = MAX_DOCUMENT_BYTES
    expires_in_seconds: int = UPLOAD_EXPIRES_SECONDS


class DownloadGrant(BaseModel):
    url: str
    expires_in_seconds: int = DOWNLOAD_EXPIRES_SECONDS


class DocumentResponse(BaseModel):
    """One document record. No S3 key and no uploader: the screen needs neither."""

    id: UUID
    filename: str
    content_type: str
    created_at: dt.datetime
