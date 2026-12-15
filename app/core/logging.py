import logging
import re
from contextvars import ContextVar

# Holds the id of the request currently being handled ("-" outside a request).
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_HANDLER_NAME = "partflow"


class RequestIdFilter(logging.Filter):
    """Stamps every log record with the current request id."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


# Second line of defence. We avoid logging personal data in the first place, but libraries
# put surprising things in error messages (a Postgres duplicate-key error says
# "Key (email)=(ann@x.com) already exists"). Whatever still slips through is masked here.
_REDACTIONS = [
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), "[jwt]"),  # a JWT always starts with eyJ
    (re.compile(r"\$argon2[\w$=,+/.-]+"), "[password-hash]"),
    (re.compile(r"(?i)(://[^:/@\s]*:)[^@\s]+@"), r"\1[secret]@"),  # password inside a URL
]


def redact(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    """Formats like the normal one, then masks emails, tokens, hashes and URL passwords.

    Applied to the finished line, so it also covers exception tracebacks.
    """

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def configure_logging() -> None:
    """Send all logs to stderr with the request id in every line. Safe to call twice."""
    root = logging.getLogger()
    if any(h.get_name() == _HANDLER_NAME for h in root.handlers):
        return
    handler = logging.StreamHandler()
    handler.set_name(_HANDLER_NAME)
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(
        RedactingFormatter("%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s")
    )
    root.addHandler(handler)
    root.setLevel(logging.INFO)
