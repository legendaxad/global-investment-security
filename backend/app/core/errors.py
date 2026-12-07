"""An exception services raise to produce an HTTP error with a {"detail": ...} body."""

from dataclasses import dataclass, field


@dataclass
class AppError(Exception):
    """A client-facing error: status code, safe message and optional headers."""

    status_code: int
    detail: str
    headers: dict[str, str] = field(default_factory=dict)


def not_found(what: str = "Not found") -> AppError:
    """404. Also used for other users' resources, so their existence is never revealed."""
    return AppError(404, what)
