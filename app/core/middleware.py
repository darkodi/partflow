import logging
import re
import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response

from app.core.logging import request_id_var

logger = logging.getLogger(__name__)

# Only accept short, boring ids from clients. Anything else could be used to
# forge or inject fake lines into our logs.
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9-]{1,64}")


async def request_context_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Give every request an id, log one summary line, and return the id in a header."""
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else str(uuid4())
    request.state.request_id = request_id  # lets error handlers read it
    token = request_id_var.set(request_id)  # lets log lines read it
    start = time.perf_counter()
    try:
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        # Method, path, status, time. Never the body, headers or query string (may hold PII).
        logger.info(
            "%s %s -> %s in %.1f ms",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
    finally:
        request_id_var.reset(token)
    response.headers["X-Request-ID"] = request_id
    # Responses hold private data: tell browsers and proxies not to store them, and not to
    # guess content types (a classic trick for running uploaded files as scripts).
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
