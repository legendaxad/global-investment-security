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
