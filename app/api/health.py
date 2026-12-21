import logging
import os

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text

from app.db.session import get_engine
from app.health import service_status

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: str
    service: str


class ReadyResponse(BaseModel):
    status: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness check: "is the process alive?". Deliberately shallow.

    If this checked the database and the database went down, Kubernetes would restart
    every healthy pod for nothing. So it never touches anything else.
    """
    return HealthResponse(**service_status())


@router.get("/ready", response_model=ReadyResponse, responses={503: {"model": ReadyResponse}})
def ready(response: Response) -> ReadyResponse:
    """Readiness check: "can this pod do its job right now?".

    Kubernetes stops sending traffic to a pod that answers 503 (it is not restarted).
    With the Postgres backend this runs `SELECT 1`; the error is logged, never returned.
    """
    if os.environ.get("STORAGE_BACKEND", "memory") == "postgres":
        try:
            with get_engine().connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception:
            logger.warning("readiness check failed: database unreachable")
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return ReadyResponse(status="not ready")
    return ReadyResponse(status="ready")
