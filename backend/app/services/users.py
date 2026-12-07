"""Small user-profile operations."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import Language, User


async def set_language(db: AsyncSession, user: User, language: Language) -> User:
    """Change the interface language (web, app and Telegram bot)."""
    user.language = language
    await db.commit()
    return user
