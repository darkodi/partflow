from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import Audit, CurrentUser, Documents, OrderRepo, Storage, SupplierOnly
from app.api.lookup import get_order_or_404
from app.audit.log import AuditAction, AuditEvent
from app.auth.models import User
from app.repositories.documents import Document
from app.schemas.documents import DocumentRequest, DocumentResponse, DownloadGrant, UploadGrant

router = APIRouter(prefix="/orders/{order_id}/documents", tags=["documents"])


@router.post("", response_model=UploadGrant, status_code=status.HTTP_201_CREATED)
def request_upload(
    order_id: UUID,
    body: DocumentRequest,
    orders: OrderRepo,
    documents: Documents,
    storage: Storage,
    audit: Audit,
    user: SupplierOnly,
) -> UploadGrant:
    """Step 1 of an upload: record the document and hand out a 5-minute signed upload form."""
    get_order_or_404(orders, user, order_id)  # a supplier can only attach to their own orders
    document = Document(
        order_id=order_id,
        uploaded_by=user.id,
        filename=body.filename,
        content_type=body.content_type,
    )
    documents.add(document)
    upload = storage.presign_upload(document.s3_key, document.content_type)
    _record(audit, user, document, AuditAction.DOCUMENT_UPLOAD_ISSUED)
    return UploadGrant(document_id=document.id, upload=upload)


@router.get("")
def list_documents(
    order_id: UUID, orders: OrderRepo, documents: Documents, user: CurrentUser
) -> list[DocumentResponse]:
    """The documents of an order, oldest first. Same visibility rule as the order itself.

    A record can exist before its file does (the upload is a separate step), so a download of
    such a document answers 409 "File not uploaded yet".
    """
    get_order_or_404(orders, user, order_id)
    return [
        DocumentResponse(
            id=d.id, filename=d.filename, content_type=d.content_type, created_at=d.created_at
        )
        for d in documents.list_for_order(order_id)
    ]


@router.get("/{document_id}/download", response_model=DownloadGrant)
def request_download(
    order_id: UUID,
    document_id: UUID,
    orders: OrderRepo,
    documents: Documents,
    storage: Storage,
    audit: Audit,
    user: CurrentUser,
) -> DownloadGrant:
    """A 60-second signed link. Suppliers only reach their own orders' documents."""
    get_order_or_404(orders, user, order_id)
    document = documents.get(order_id, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not storage.exists(document.s3_key):
        # The record exists but the supplier never finished step 2 (the upload to S3).
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="File not uploaded yet")
    url = storage.presign_download(document.s3_key, document.filename, document.content_type)
    _record(audit, user, document, AuditAction.DOCUMENT_DOWNLOAD_ISSUED)
    return DownloadGrant(url=url)


def _record(audit: Audit, user: User, document: Document, action: AuditAction) -> None:
    audit.record(
        AuditEvent(
            order_id=document.order_id,
            actor_id=user.id,
            actor_role=user.role,
            action=action,
            details={"document_id": str(document.id)},  # an id, never the filename
        )
    )
