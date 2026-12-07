"""The user's notifications: newest-first list with cursor pagination, and mark-as-read."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, not_found
from app.models.base import utcnow
from app.models.features import Notification
from app.models.user import User


def decode_cursor(cursor: str | None) -> int | None:
    """The cursor is the id of the last notification on the previous page."""
    if cursor is None:
        return None
    try:
        value = int(cursor)
    except ValueError:
        raise AppError(422, "Invalid cursor") from None
    if value <= 0:
        raise AppError(422, "Invalid cursor")
    return value


async def list_notifications(
    db: AsyncSession, user: User, limit: int, before: str | None
) -> tuple[list[Notification], str | None]:
    """A page of the user's notifications, newest first, plus the next cursor (or None).

    Ids grow with insertion, so ordering by id gives newest first and a stable cursor.
    """
    stmt = select(Notification).where(Notification.user_id == user.id)
    if (before_id := decode_cursor(before)) is not None:
        stmt = stmt.where(Notification.id < before_id)
    rows = list(await db.scalars(stmt.order_by(Notification.id.desc()).limit(limit + 1)))
    next_cursor = str(rows[limit - 1].id) if len(rows) > limit else None
    return rows[:limit], next_cursor


async def mark_read(db: AsyncSession, user: User, notification_id: int) -> Notification:
    """Mark one of the user's notifications as read (idempotent). 404 for others' ids."""
    notification = await db.scalar(
        select(Notification).where(Notification.id == notification_id, Notification.user_id == user.id)
    )
    if notification is None:
        raise not_found("Notification not found")
    if notification.read_at is None:
        notification.read_at = utcnow()
        await db.commit()
    return notification
