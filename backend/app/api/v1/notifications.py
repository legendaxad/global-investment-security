"""Notification routes (prefix /notifications). Logic lives in app.services.notifications."""

from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.api.deps import CurrentUser, DbSession
from app.schemas.features import NotificationOut, NotificationsResponse
from app.services import notifications as service

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationsResponse)
async def list_notifications(
    user: CurrentUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[str | None, Query(max_length=20, description="next_cursor from the previous page")] = None,
) -> NotificationsResponse:
    """Your notifications, newest first."""
    items, next_cursor = await service.list_notifications(db, user, limit, before)
    return NotificationsResponse(
        items=[NotificationOut.model_validate(n) for n in items], next_cursor=next_cursor
    )


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_read(
    notification_id: Annotated[int, Path(ge=1, le=2**63 - 1)], user: CurrentUser, db: DbSession
) -> NotificationOut:
    """Mark a notification as read."""
    return NotificationOut.model_validate(await service.mark_read(db, user, notification_id))
