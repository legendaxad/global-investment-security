"""/watchlist (with Price / Remove buttons), /add SYMBOL, /remove SYMBOL."""

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message, User

from app.api_client import BackendClient
from app.formatting import added_message, plain, price_message, removed_message, watchlist_message
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import WatchCb, watchlist_keyboard
from app.parsing import parse_symbol


async def _render(api: BackendClient, user: User) -> tuple[str, object, str]:
    result = await api.watchlist(user.id)
    lang, _ = lang_tz(result, user)
    return watchlist_message(result.data, lang), watchlist_keyboard(result.data, lang), lang


async def show(message: Message, api: BackendClient) -> None:
    assert message.from_user is not None
    text, keyboard, _ = await _render(api, message.from_user)
    await message.answer(text, reply_markup=keyboard)  # type: ignore[arg-type]


async def add_or_remove(message: Message, command: CommandObject, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    symbol = parse_symbol(command.args)
    if symbol is None:
        await message.answer(t(telegram_lang(user), "symbol_usage", command=command.command))
        return
    if command.command == "add":
        added = await api.add_to_watchlist(user.id, symbol)
        lang, _ = lang_tz(added, user)
        await message.answer(added_message(added.data.symbol, added.data.name, lang))
    else:
        removed = await api.remove_from_watchlist(user.id, symbol)
        lang, _ = lang_tz(removed, user)
        await message.answer(removed_message(symbol, lang))


async def on_price(callback: CallbackQuery, callback_data: WatchCb, api: BackendClient) -> None:
    result = await api.quote(callback.from_user.id, callback_data.symbol)
    lang, tz = lang_tz(result, callback.from_user)
    if isinstance(callback.message, Message):
        await callback.message.answer(price_message(result.data, lang, tz))
    await callback.answer()


async def on_remove(callback: CallbackQuery, callback_data: WatchCb, api: BackendClient) -> None:
    removed = await api.remove_from_watchlist(callback.from_user.id, callback_data.symbol)
    lang, _ = lang_tz(removed, callback.from_user)
    if isinstance(callback.message, Message):
        text, keyboard, _ = await _render(api, callback.from_user)
        await callback.message.edit_text(text, reply_markup=keyboard)  # type: ignore[arg-type]
    await callback.answer(plain(removed_message(callback_data.symbol, lang)))


def build_router() -> Router:
    router = private_router("watchlist")
    router.message.register(show, Command("watchlist"))
    router.message.register(add_or_remove, Command("add", "remove"))
    router.callback_query.register(on_price, WatchCb.filter(F.action == "price"))
    router.callback_query.register(on_remove, WatchCb.filter(F.action == "remove"))
    return router
