"""Anything not handled above: unknown commands, photos and stickers get a short hint."""

from aiogram import Router
from aiogram.types import CallbackQuery, Message

from app.handlers.common import private_router, telegram_lang
from app.i18n import t


async def unknown(message: Message) -> None:
    # Telegram's language, so a stream of random messages costs no backend calls.
    await message.answer(t(telegram_lang(message.from_user), "unknown"))


async def stale_button(callback: CallbackQuery) -> None:
    await callback.answer()


def build_router() -> Router:
    router = private_router("fallback")
    router.message.register(unknown)
    router.callback_query.register(stale_button)
    return router
