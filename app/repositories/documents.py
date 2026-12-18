"""Document records: who uploaded what to which order. The file itself lives in S3."""

import datetime as dt
import uuid
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DocumentRow


class Document(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    order_id: uuid.UUID
    uploaded_by: uuid.UUID
    filename: str  # what the supplier called it. Shown to people, NEVER used in the S3 key.
    content_type: str
    created_at: dt.datetime = Field(default_factory=lambda: dt.datetime.now(dt.UTC))

    @property
    def s3_key(self) -> str:
        """Built only from ids WE made. A hostile filename can't reach the key ("../../x")."""
        return f"orders/{self.order_id}/{self.id}"


class DocumentRepository(Protocol):
    def add(self, document: Document) -> None: ...

    def get(self, order_id: uuid.UUID, document_id: uuid.UUID) -> Document | None:
        """Scoped by order: a document id from another order finds nothing."""
        ...

    def list_for_order(self, order_id: uuid.UUID) -> list[Document]:
        """The documents of one order, oldest first."""
        ...


class InMemoryDocumentRepository:
    def __init__(self) -> None:
        self._documents: dict[uuid.UUID, Document] = {}

    def add(self, document: Document) -> None:
        self._documents[document.id] = document

    def get(self, order_id: uuid.UUID, document_id: uuid.UUID) -> Document | None:
        found = self._documents.get(document_id)
        return found if found is not None and found.order_id == order_id else None

    def list_for_order(self, order_id: uuid.UUID) -> list[Document]:
        mine = [d for d in self._documents.values() if d.order_id == order_id]
        return sorted(mine, key=lambda d: d.created_at)


class PostgresDocumentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, document: Document) -> None:
        self._session.add(
            DocumentRow(
                id=document.id,
                order_id=document.order_id,
                uploaded_by=document.uploaded_by,
                filename=document.filename,
                content_type=document.content_type,
            )
        )
        self._session.commit()

    def get(self, order_id: uuid.UUID, document_id: uuid.UUID) -> Document | None:
        row = self._session.scalar(
            select(DocumentRow).where(
                DocumentRow.id == document_id, DocumentRow.order_id == order_id
            )
        )
        if row is None:
            return None
        return Document(
            id=row.id,
            order_id=row.order_id,
            uploaded_by=row.uploaded_by,
            filename=row.filename,
            content_type=row.content_type,
            created_at=row.created_at,
        )

    def list_for_order(self, order_id: uuid.UUID) -> list[Document]:
        rows = self._session.scalars(
            select(DocumentRow)
            .where(DocumentRow.order_id == order_id)
            .order_by(DocumentRow.created_at, DocumentRow.id)
        )
        return [
            Document(
                id=r.id,
                order_id=r.order_id,
                uploaded_by=r.uploaded_by,
                filename=r.filename,
                content_type=r.content_type,
                created_at=r.created_at,
            )
            for r in rows
        ]
