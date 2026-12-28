"""/add SYMBOL, /remove SYMBOL and the watchlist's buttons (the list itself: app.handlers.home)."""

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app.api_client import BackendClient
from app.formatting import added_message, plain, price_message, removed_message
from app.handlers import home
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import NavCb, StockCb, WatchCb, home_only
from app.parsing import parse_symbol
from app.site import SiteInfo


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
        text = added_message(added.data.symbol, added.data.name, lang)
    else:
        removed = await api.remove_from_watchlist(user.id, symbol)
        lang, _ = lang_tz(removed, user)
        text = removed_message(symbol, lang)
    keyboard = home_only(lang, (f"📈 {symbol}", StockCb(action="new", symbol=symbol)),
                         (t(lang, "nav_watchlist"), NavCb(page="watchlist")))
    await message.answer(text, reply_markup=keyboard)


async def on_price(callback: CallbackQuery, callback_data: WatchCb, api: BackendClient) -> None:
    """The Price button of older lists still in the chat (new ones open the stock card)."""
    result = await api.quote(callback.from_user.id, callback_data.symbol)
    lang, tz = lang_tz(result, callback.from_user)
    if isinstance(callback.message, Message):
        await callback.message.answer(price_message(result.data, lang, tz))
    await callback.answer()


async def on_remove(callback: CallbackQuery, callback_data: WatchCb, api: BackendClient, site: SiteInfo) -> None:
    removed = await api.remove_from_watchlist(callback.from_user.id, callback_data.symbol)
    lang, _ = lang_tz(removed, callback.from_user)
    await home.update(callback, "watchlist", api, site)
    await callback.answer(plain(removed_message(callback_data.symbol, lang)))


def build_router() -> Router:
    router = private_router("watchlist")
    router.message.register(add_or_remove, Command("add", "remove"))
    router.callback_query.register(on_price, WatchCb.filter(F.action == "price"))
    router.callback_query.register(on_remove, WatchCb.filter(F.action == "remove"))
    return router
