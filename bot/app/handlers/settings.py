"""/lang <code> and /unlink (with a confirm button)."""

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app.api_client import BackendClient
from app.handlers.common import best_effort_lang, lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import UnlinkCb, unlink_keyboard
from app.parsing import parse_language


async def set_language(message: Message, command: CommandObject, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    language = parse_language(command.args)
    if language is None:
        await message.answer(t(telegram_lang(user), "lang_usage"))
        return
    result = await api.set_language(user.id, language)
    lang, _ = lang_tz(result, user)
    await message.answer(t(lang, "lang_set"))


async def unlink(message: Message, api: BackendClient) -> None:
    assert message.from_user is not None
    lang = await best_effort_lang(api, message.from_user)
    await message.answer(t(lang, "unlink_confirm"), reply_markup=unlink_keyboard(lang))


async def on_unlink(callback: CallbackQuery, callback_data: UnlinkCb, api: BackendClient) -> None:
    lang = await best_effort_lang(api, callback.from_user)
    if callback_data.confirm:
        await api.unlink(callback.from_user.id)
        text = t(lang, "unlinked")
    else:
        text = t(lang, "cancelled")
    if isinstance(callback.message, Message):
        await callback.message.edit_text(text)
    await callback.answer()


def build_router() -> Router:
    router = private_router("settings")
    router.message.register(set_language, Command("lang"))
    router.message.register(unlink, Command("unlink"))
    router.callback_query.register(on_unlink, UnlinkCb.filter())
    return router
