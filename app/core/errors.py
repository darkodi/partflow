import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.audit.log import AuditUnavailableError
from app.models import InvalidTransitionError
from app.queue.shipments import QueueUnavailableError
from app.repositories.orders import UnknownSupplierError
from app.repositories.shipments import TrackingNumberConflictError
from app.storage.documents import DocumentStorageUnavailableError

logger = logging.getLogger(__name__)


def register_error_handlers(app: FastAPI) -> None:
    """Turn exceptions into clean, safe HTTP responses in one place."""

    @app.exception_handler(InvalidTransitionError)
    async def invalid_transition(_: Request, exc: Exception) -> JSONResponse:
        # A valid request that conflicts with the order's current state.
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})

    @app.exception_handler(UnknownSupplierError)
    async def unknown_supplier(_: Request, exc: Exception) -> JSONResponse:
        # The request is well-formed but refers to something that does not exist.
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": "Unknown supplier"},
        )

    @app.exception_handler(AuditUnavailableError)
    async def audit_unavailable(_: Request, exc: Exception) -> JSONResponse:
        # A dependency is down, not a bug in our code: 503 tells clients it is worth retrying.
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Audit log unavailable"},
        )

    @app.exception_handler(QueueUnavailableError)
    async def queue_unavailable(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Shipment queue unavailable, please retry"},
        )

    @app.exception_handler(DocumentStorageUnavailableError)
    async def storage_unavailable(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Document storage unavailable, please retry"},
        )

    @app.exception_handler(TrackingNumberConflictError)
    async def tracking_conflict(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "Tracking number already used"},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)  # noqa: S101 (narrowing for mypy)
        # Keep what the client needs to fix the request. Drop `input`, which would
        # echo their data (possibly sensitive) back to them.
        errors = [{"type": e["type"], "loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content={"detail": errors}
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Full details go to our logs only. The client gets a generic message and an id
        # they can quote to us.
        logger.error("Unhandled error", exc_info=exc)
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error", "request_id": request_id},
        )
