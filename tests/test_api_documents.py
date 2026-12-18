"""Document endpoints: who may ask for links, and what the records look like."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_document_storage
from app.audit.log import AuditAction, InMemoryAuditLog
from app.auth.models import User
from app.main import app
from app.storage.documents import DocumentStorageUnavailableError, InMemoryDocumentStorage
from tests.helpers import Bearer, make_order

Mem = InMemoryDocumentStorage

DOC = {"filename": "invoice 1.pdf", "content_type": "application/pdf"}


@pytest.fixture
def storage() -> InMemoryDocumentStorage:
    store = InMemoryDocumentStorage()
    app.dependency_overrides[get_document_storage] = lambda: store
    return store


def request_upload(
    client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    order_id: str,
    who: str = "supplier7",
) -> dict[str, object]:
    response = client.post(f"/orders/{order_id}/documents", json=DOC, headers=bearer(people[who]))
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_supplier_gets_an_upload_form_with_a_server_chosen_key(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    storage: Mem,
    audit_log: InMemoryAuditLog,
) -> None:
    order_id = make_order(anon_client, people, bearer)
    grant = request_upload(anon_client, people, bearer, order_id)
    key = grant["upload"]["fields"]["key"]  # type: ignore[index]
    assert key == f"orders/{order_id}/{grant['document_id']}"  # no filename in the key
    assert grant["max_bytes"] == 10 * 1024 * 1024
    [created, issued] = audit_log.for_order(UUID(order_id))
    assert issued.action == AuditAction.DOCUMENT_UPLOAD_ISSUED
    assert issued.details == {"document_id": str(grant["document_id"])}  # id only, no filename


@pytest.mark.parametrize("who", ["buyer", "admin"])
def test_only_suppliers_may_upload(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    storage: Mem,
    who: str,
) -> None:
    order_id = make_order(anon_client, people, bearer)
    response = anon_client.post(
        f"/orders/{order_id}/documents", json=DOC, headers=bearer(people[who])
    )
    assert response.status_code == 403


def test_another_suppliers_order_looks_missing(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    storage: Mem,
) -> None:
    order_id = make_order(anon_client, people, bearer)
    response = anon_client.post(
        f"/orders/{order_id}/documents", json=DOC, headers=bearer(people["supplier8"])
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"filename": "../../etc/passwd", "content_type": "application/pdf"},
        {"filename": "a\\b.pdf", "content_type": "application/pdf"},
        {"filename": "", "content_type": "application/pdf"},
        {"filename": "x" * 256, "content_type": "application/pdf"},
        {"filename": "x.html", "content_type": "text/html"},
        {"filename": "x.exe", "content_type": "application/x-msdownload"},
        {"filename": "x.pdf", "content_type": "application/pdf", "key": "other"},
    ],
)
def test_bad_requests_are_a_422(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    storage: Mem,
    body: dict[str, str],
) -> None:
    order_id = make_order(anon_client, people, bearer)
    response = anon_client.post(
        f"/orders/{order_id}/documents", json=body, headers=bearer(people["supplier7"])
    )
    assert response.status_code == 422


def test_download_waits_for_the_upload_then_gives_a_link(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    storage: Mem,
    audit_log: InMemoryAuditLog,
) -> None:
    order_id = make_order(anon_client, people, bearer)
    grant = request_upload(anon_client, people, bearer, order_id)
    path = f"/orders/{order_id}/documents/{grant['document_id']}/download"

    early = anon_client.get(path, headers=bearer(people["buyer"]))
    assert early.status_code == 409  # the record exists, the file does not

    storage.uploaded.add(f"orders/{order_id}/{grant['document_id']}")  # step 2 happens
    ok = anon_client.get(path, headers=bearer(people["buyer"]))
    assert ok.status_code == 200
    assert ok.json()["expires_in_seconds"] == 60
    assert audit_log.for_order(UUID(order_id))[-1].action == AuditAction.DOCUMENT_DOWNLOAD_ISSUED


def test_the_other_supplier_cannot_download(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    storage: Mem,
) -> None:
    order_id = make_order(anon_client, people, bearer)
    grant = request_upload(anon_client, people, bearer, order_id)
    storage.uploaded.add(f"orders/{order_id}/{grant['document_id']}")
    response = anon_client.get(
        f"/orders/{order_id}/documents/{grant['document_id']}/download",
        headers=bearer(people["supplier8"]),
    )
    assert response.status_code == 404


def test_a_document_id_from_another_order_finds_nothing(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    storage: Mem,
) -> None:
    first = make_order(anon_client, people, bearer)
    second = make_order(anon_client, people, bearer)
    grant = request_upload(anon_client, people, bearer, first)
    storage.uploaded.add(f"orders/{first}/{grant['document_id']}")
    response = anon_client.get(
        f"/orders/{second}/documents/{grant['document_id']}/download",
        headers=bearer(people["buyer"]),
    )
    assert response.status_code == 404


def test_no_token_is_a_401(anon_client: TestClient) -> None:
    assert anon_client.post(f"/orders/{UUID(int=1)}/documents", json=DOC).status_code == 401


def test_a_storage_outage_is_a_503(
    anon_client: TestClient,
    people: dict[str, User],
    bearer: Bearer,
    storage: Mem,
) -> None:
    order_id = make_order(anon_client, people, bearer)
    grant = request_upload(anon_client, people, bearer, order_id)

    class Down(InMemoryDocumentStorage):
        def exists(self, key: str) -> bool:
            raise DocumentStorageUnavailableError

    app.dependency_overrides[get_document_storage] = Down
    response = anon_client.get(
        f"/orders/{order_id}/documents/{grant['document_id']}/download",
        headers=bearer(people["buyer"]),
    )
    assert response.status_code == 503


def test_the_documents_of_an_order_are_listed_for_those_who_may_see_it(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer, storage: Mem
) -> None:
    order_id = make_order(anon_client, people, bearer)
    grant = request_upload(anon_client, people, bearer, order_id)
    for who in ("supplier7", "buyer"):
        response = anon_client.get(f"/orders/{order_id}/documents", headers=bearer(people[who]))
        assert response.status_code == 200
        [doc] = response.json()
        assert doc["id"] == str(grant["document_id"])
        assert doc["filename"] == "invoice 1.pdf"
        assert "s3_key" not in doc and "uploaded_by" not in doc  # the screen needs neither


def test_an_order_without_documents_gives_an_empty_list(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer, storage: Mem
) -> None:
    order_id = make_order(anon_client, people, bearer)
    response = anon_client.get(f"/orders/{order_id}/documents", headers=bearer(people["buyer"]))
    assert response.status_code == 200
    assert response.json() == []


def test_another_suppliers_order_has_no_visible_document_list(
    anon_client: TestClient, people: dict[str, User], bearer: Bearer, storage: Mem
) -> None:
    order_id = make_order(anon_client, people, bearer)
    request_upload(anon_client, people, bearer, order_id)
    other = anon_client.get(f"/orders/{order_id}/documents", headers=bearer(people["supplier8"]))
    assert other.status_code == 404
    assert anon_client.get(f"/orders/{order_id}/documents").status_code == 401
