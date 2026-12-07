"""Logging with secrets masked: the bot token, BOT_API_SECRET and any bot<id>:<token> URL path.

The filter sits on the root handler, so it covers every logger (aiogram, aiohttp, httpx, ours).
We log command names and telegram ids only, never message text.
"""

import json
import logging
import re
from datetime import UTC, datetime

_BOT_TOKEN_RE = re.compile(r"\d{5,}:[A-Za-z0-9_-]{20,}")


class SecretMaskingFilter(logging.Filter):
    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        self._secrets = [s for s in secrets if s]

    def mask(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return _BOT_TOKEN_RE.sub("***", text)

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        masked = self.mask(message)
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self.mask(record.exc_text)
        if masked != message:
            record.msg, record.args = masked, None
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line (LOG_FORMAT=json, for production)."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_text or record.exc_info:
            entry["exc"] = record.exc_text or self.formatException(record.exc_info)  # type: ignore[arg-type]
        return json.dumps(entry, ensure_ascii=False)


def setup_logging(level: str, secrets: list[str], fmt: str = "text") -> logging.Handler:
    """Configure the root logger with one masking handler. Returns the handler."""
    handler = logging.StreamHandler()
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(SecretMaskingFilter(secrets))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # httpx logs every request URL at INFO; our backend URLs hold no secrets, but keep it quiet.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # aiohttp.access logs every webhook URL, which contains the secret path: keep it off.
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    return handler


def init_sentry(dsn: str | None, environment: str, secrets: list[str]) -> bool:
    """Optional Sentry. Events carry the error and stack only: no message text, no request
    data, no breadcrumbs (they could hold chat content), and secrets are masked."""
    if not dsn:
        return False
    import sentry_sdk

    masker = SecretMaskingFilter(secrets)

    def before_send(event: dict, _hint: dict) -> dict:  # type: ignore[type-arg]
        event.pop("request", None)
        event.pop("user", None)
        event.pop("breadcrumbs", None)
        event.pop("extra", None)
        return json.loads(masker.mask(json.dumps(event, default=str)))

    sentry_sdk.init(
        dsn=dsn, environment=environment, send_default_pii=False, traces_sample_rate=0.0,
        max_request_body_size="never", before_send=before_send, server_name="bot",  # type: ignore[arg-type]
    )
    return True
