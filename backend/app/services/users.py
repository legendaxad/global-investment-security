"""Small user-profile operations."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import Language, User


async def set_language(db: AsyncSession, user: User, language: Language) -> User:
    """Change the interface language (web, app and Telegram bot)."""
    user.language = language
    await db.commit()
    return user


async def update_profile(
    db: AsyncSession, user: User, *, display_name: str | None, language: Language | None, timezone: str | None
) -> User:
    """Change display name, language and/or timezone (validated by the schema)."""
    if display_name is not None:
        user.display_name = display_name
    if language is not None:
        user.language = language
    if timezone is not None:
        user.timezone = timezone
    await db.commit()
    return user


async def update_reminders(db: AsyncSession, user: User, *, earnings: bool | None, dividends: bool | None) -> User:
    """Turn the Telegram earnings and/or dividend reminders on or off (None = leave as it is)."""
    changed = False
    if earnings is not None and earnings != user.earnings_reminders:
        user.earnings_reminders = earnings
        changed = True
    if dividends is not None and dividends != user.dividend_reminders:
        user.dividend_reminders = dividends
        changed = True
    if changed:
        await db.commit()
        await db.refresh(user)
    return user
