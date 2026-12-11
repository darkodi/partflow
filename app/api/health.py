from fastapi import APIRouter
from pydantic import BaseModel

from app.health import service_status

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness check: Kubernetes and load balancers call this to see if we are up."""
    return HealthResponse(**service_status())
