"""A tiny pure function so we have something real to test in Module 0."""


def service_status() -> dict[str, str]:
    """Return the status payload the future GET /health endpoint will serve."""
    return {"status": "ok", "service": "partflow"}
