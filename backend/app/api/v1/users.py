"""User routes."""

from fastapi import APIRouter, Response, status

from app.api.deps import Client, CurrentUser, DbSession, RedisClient
from app.schemas.auth import DeleteAccountRequest, UserOut, UserUpdate
from app.services import admin_bot
from app.services.account import delete_account
from app.services.users import update_profile

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
async def read_me(user: CurrentUser) -> UserOut:
    """Return the logged-in user's profile."""
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut)
async def update_me(data: UserUpdate, user: CurrentUser, db: DbSession) -> UserOut:
    """Update display name, language, timezone (an IANA zone such as Asia/Seoul) and/or
    whether to get announcements on Telegram."""
    user = await update_profile(
        db, user, display_name=data.display_name, language=data.language, timezone=data.timezone
    )
    if data.announcements_enabled is not None:
        user = await admin_bot.set_announcements(db, user, data.announcements_enabled, channel="web")
    changed = False
    if data.earnings_reminders is not None and data.earnings_reminders != user.earnings_reminders:
        user.earnings_reminders = data.earnings_reminders
        changed = True
    if data.dividend_reminders is not None and data.dividend_reminders != user.dividend_reminders:
        user.dividend_reminders = data.dividend_reminders
        changed = True
    if changed:
        await db.commit()
        await db.refresh(user)
    return UserOut.model_validate(user)


@router.post("/me/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(
    data: DeleteAccountRequest, user: CurrentUser, db: DbSession, redis: RedisClient, client: Client
) -> Response:
    """Delete the account: confirm with the password (and a 2FA code if 2FA is on).

    Personal data is removed, every session is revoked and Telegram is unlinked.
    """
    await delete_account(db, redis, user, client, password=data.password, code=data.code)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
