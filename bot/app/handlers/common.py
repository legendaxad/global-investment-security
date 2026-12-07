"""Helpers shared by handlers."""

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.types import User

from app.api_client import ApiError, ApiResult, BackendClient, UserPrefs
from app.i18n import normalize_language


def private_router(name: str) -> Router:
    """A router that only sees private chats: groups and channels are ignored."""
    router = Router(name=name)
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)
    return router


def telegram_lang(user: User | None) -> str:
    """The Telegram app's language, as a fallback before we know the user's setting."""
    return normalize_language(user.language_code if user else None)


def lang_tz(result: ApiResult[object], user: User | None) -> tuple[str, str]:
    prefs = result.prefs or UserPrefs(language=telegram_lang(user))
    return normalize_language(prefs.language), prefs.timezone


async def best_effort_lang(api: BackendClient, user: User) -> str:
    """The linked user's language, or Telegram's when not linked / backend down."""
    try:
        result = await api.me(user.id)
    except ApiError as err:
        return normalize_language(err.prefs.language) if err.prefs else telegram_lang(user)
    return lang_tz(result, user)[0]
