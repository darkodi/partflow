from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import audit, auth, documents, health, orders, shipments
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import request_context_middleware


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Runs once when the server starts (before `yield`) and once when it stops."""
    configure_logging()
    yield


app = FastAPI(title="PartFlow", version="0.1.0", lifespan=lifespan)
app.middleware("http")(request_context_middleware)
register_error_handlers(app)
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(orders.router)
app.include_router(audit.router)
app.include_router(shipments.router)
app.include_router(documents.router)
