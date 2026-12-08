"""Logging (text or JSON) and optional Sentry, for the API and the worker.

* LOG_FORMAT=json gives one JSON object per line (for production log shipping).
* Secrets are masked on the root handler (the same RedactingFilter as provider logs).
* Sentry starts only if SENTRY_DSN is set. send_default_pii is off, and `scrub` removes
  anything that looks like a password, token, cookie, secret or Authorization header
  before an event leaves the process.
"""

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

from app.core.config import settings
from app.providers.http import RedactingFilter

SENSITIVE_KEY = re.compile(
    r"pass(word)?|secret|token|authorization|cookie|session|api[-_]?key|x-bot-secret|code|otp|dsn|set-cookie",
    re.IGNORECASE,
)
FILTERED = "[Filtered]"
# Loggers that libraries configure with their own handlers: route them through ours.
_LIBRARY_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access", "arq", "arq.worker", "arq.jobs")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


class AccessLogFilter(logging.Filter):
    """uvicorn access lines without query strings (the same rule as the Nginx logs)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if record.name == "uvicorn.access" and isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            record.args = (args[0], args[1], args[2].split("?", 1)[0], args[3], args[4])
        return True


def setup_logging(service: str, *, fmt: str | None = None, level: str | None = None) -> logging.Handler:
    """Configure the root logger once; every library logger propagates to it."""
    handler = logging.StreamHandler()
    if (fmt or settings.LOG_FORMAT) == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(AccessLogFilter())
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level or settings.LOG_LEVEL)
    for name in _LIBRARY_LOGGERS:
        lib = logging.getLogger(name)
        lib.handlers[:] = []
        lib.propagate = True
    logging.getLogger("app").propagate = True
    logging.getLogger("app").handlers[:] = []
    logging.getLogger(__name__).debug("logging configured for %s", service)
    return handler


def scrub(value: Any, depth: int = 0) -> Any:
    """Recursively replace values under sensitive keys (dicts, lists, header pairs)."""
    if depth > 12:
        return FILTERED
    if isinstance(value, dict):
        return {
            k: (FILTERED if isinstance(k, str) and SENSITIVE_KEY.search(k) else scrub(v, depth + 1))
            for k, v in value.items()
        }
    if isinstance(value, list):
        # Sentry sends headers as [[name, value], ...] in some places.
        out = []
        for item in value:
            if isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[0], str) and SENSITIVE_KEY.search(item[0]):
                out.append([item[0], FILTERED])
            else:
                out.append(scrub(item, depth + 1))
        return out
    return value


def before_send(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("cookies", None)
        request.pop("data", None)  # request bodies can hold passwords and codes
        if "query_string" in request:
            request["query_string"] = FILTERED
    event.pop("user", None)
    return scrub(event)


def init_sentry(service: str) -> bool:
    if settings.SENTRY_DSN is None:
        return False
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.SENTRY_DSN.get_secret_value(),
        environment=settings.SENTRY_ENVIRONMENT,
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        send_default_pii=False,
        max_request_body_size="never",
        before_send=before_send,  # type: ignore[arg-type]
        before_send_transaction=before_send,  # type: ignore[arg-type]
        server_name=service,
    )
    logging.getLogger(__name__).info("sentry enabled for %s", service)
    return True
