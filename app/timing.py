"""Small timing helpers: a context manager and a decorator built on top of it."""

import logging
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import wraps

logger = logging.getLogger(__name__)


@contextmanager
def timer(label: str) -> Generator[None]:
    """Log how long the `with` block took, even if it raised an exception."""
    start = time.perf_counter()
    try:
        yield  # the body of the `with` block runs here
    finally:
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.info("%s took %.1f ms", label, elapsed_ms)


def timed[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Decorator: log how long each call to `func` takes.

    Logs only the function's name, never its arguments (they may contain PII).
    """

    @wraps(func)  # keep the original name and docstring
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with timer(func.__qualname__):
            return func(*args, **kwargs)

    return wrapper
