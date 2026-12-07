"""An exception services raise to produce an HTTP error with a {"detail": ...} body."""

from dataclasses import dataclass, field


@dataclass
class AppError(Exception):
    """A client-facing error: status code, safe message and optional headers.

    `code` is an optional stable, machine-readable reason (e.g. "already_in_watchlist")
    that clients such as the Telegram bot use to pick a translated message.
    """

    status_code: int
    detail: str
    headers: dict[str, str] = field(default_factory=dict)
    code: str | None = None


def not_found(what: str = "Not found", code: str | None = None) -> AppError:
    """404. Also used for other users' resources, so their existence is never revealed."""
    return AppError(404, what, code=code)
